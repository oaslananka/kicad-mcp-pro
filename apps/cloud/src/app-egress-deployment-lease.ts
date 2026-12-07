/** Local cooperative deployment lease, using the existing watcher's lock filename.
 * The caller must choose an independently trusted private runtime directory.
 * This is not a host-wide barrier against non-cooperating Docker/firewall writers.
 * Keep callbacks synchronous; the lease ends when the callback returns.
 */
import {execFileSync} from "node:child_process";
import {closeSync,constants,fstatSync,lstatSync,openSync,realpathSync,type Stats} from "node:fs";
import {isAbsolute,join} from "node:path";

type Lease={assertHeld:()=>void};
function sameIdentity(a:Stats,b:Stats):boolean{
  return a.dev===b.dev&&a.ino===b.ino;
}
function privateDirectory(path:string,uid:number):Stats{
  const info=lstatSync(path);
  if(!isAbsolute(path)||realpathSync(path)!==path||!info.isDirectory()||
    info.uid!==uid||(info.mode&0o777)!==0o700)throw new Error("UNSAFE_LEASE_DIRECTORY");
  return info;
}
function privateLock(info:Stats,uid:number):boolean{
  return info.isFile()&&info.uid===uid&&info.nlink===1&&(info.mode&0o777)===0o600;
}
function acquire(fd:number):void{
  // flock on an inherited descriptor locks the same open file description
  // retained by this process; no shell or lock-file unlink/recreate cycle.
  execFileSync("/usr/bin/flock",["--exclusive","--nonblock","3"],{
    stdio:["ignore","ignore","ignore",fd],timeout:2_000,
    env:{PATH:"/usr/sbin:/usr/bin:/sbin:/bin",LC_ALL:"C"}});
}
export function withDeploymentLease<T>(directory:string,operation:(lease:Lease)=>T):T{
  if(process.platform!=="linux"||!process.getuid)throw new Error("LEASE_PLATFORM_UNSUPPORTED");
  const uid=process.getuid();
  const initialDirectory=privateDirectory(directory,uid);
  const path=join(directory,"kicad-cloud-production.lock");
  const fd=openSync(path,constants.O_RDWR|constants.O_CREAT|constants.O_NOFOLLOW|constants.O_NONBLOCK,0o600);
  let held=false;
  try{
    const identity=fstatSync(fd);
    if(!privateLock(identity,uid))throw new Error("UNSAFE_LEASE_FILE");
    acquire(fd);
    held=true;
    const lease:Lease={assertHeld:()=>{
      if(!held)throw new Error("LEASE_NOT_HELD");
      const current=lstatSync(path);
      if(!sameIdentity(initialDirectory,privateDirectory(directory,uid))||
        !privateLock(current,uid)||!sameIdentity(identity,current))
        throw new Error("LEASE_IDENTITY_CHANGED");
    }};
    lease.assertHeld();
    return operation(lease);
  }finally{
    held=false;
    closeSync(fd);
  }
}
