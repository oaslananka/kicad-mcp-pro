import assert from "node:assert/strict";
import {test} from "node:test";
import {mkdtempSync,rmSync,chmodSync,renameSync,writeFileSync,symlinkSync,copyFileSync,mkdirSync,existsSync,readFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {spawnSync} from "node:child_process";
import {withDeploymentLease} from "../src/app-egress-deployment-lease.js";
const linux={skip:process.platform!=="linux"};
function fixture(){
  const directory=mkdtempSync(join(tmpdir(),"kcp-lease-"));
  chmodSync(directory,0o700);
  return {directory,path:join(directory,"kicad-cloud-production.lock")};
}
function contender(path:string):number|null{
  return spawnSync("/usr/bin/flock",["--exclusive","--nonblock",path,"/usr/bin/true"],
    {stdio:"ignore",timeout:2000}).status;
}
test("kernel lock excludes a separate process, and closes even on failure",linux,()=>{
  const f=fixture();
  const previous=process.cwd();
  try{
    process.chdir(f.directory);
    assert.equal(withDeploymentLease(lease=>{
      lease.assertHeld();
      assert.equal(contender(f.path),1);
      assert.throws(()=>withDeploymentLease(()=>assert.fail("concurrent holder")));
      return "held";
    }),"held");
    assert.equal(contender(f.path),0);
    assert.throws(()=>withDeploymentLease(()=>{throw new Error("fixture");}),/fixture/);
    assert.equal(contender(f.path),0);
  }finally{process.chdir(previous);rmSync(f.directory,{recursive:true,force:true});}
});
test("a replaced lock inode invalidates the active assertion and stale lease cannot be reused",linux,()=>{
  const f=fixture();
  const previous=process.cwd();
  try{
    process.chdir(f.directory);
    const captured=withDeploymentLease(lease=>{
      renameSync(f.path,f.path+".old");
      writeFileSync(f.path,"",{mode:0o600});
      assert.throws(()=>lease.assertHeld(),/LEASE_IDENTITY_CHANGED/);
      return lease;
    });
    assert.throws(()=>captured.assertHeld(),/LEASE_NOT_HELD/);
  }finally{process.chdir(previous);rmSync(f.directory,{recursive:true,force:true});}
});
test("unsafe directory, symlink and insecure existing lock never enter callback",linux,()=>{
  const f=fixture();
  const previous=process.cwd();
  try{
    process.chdir(f.directory);
    chmodSync(f.directory,0o755);
    assert.throws(()=>withDeploymentLease(()=>assert.fail("unsafe directory")));
    chmodSync(f.directory,0o700);
    writeFileSync(f.path+".target","sentinel",{mode:0o600});
    symlinkSync(f.path+".target",f.path);
    assert.throws(()=>withDeploymentLease(()=>assert.fail("symlink")));
    rmSync(f.path);
    writeFileSync(f.path,"",{mode:0o644});
    assert.throws(()=>withDeploymentLease(()=>assert.fail("unsafe lock")));
  }finally{process.chdir(previous);rmSync(f.directory,{recursive:true,force:true});}
});

test("changing the private working directory cannot retain a valid lease",linux,()=>{
  const f=fixture();
  const g=fixture();
  const previous=process.cwd();
  try{
    process.chdir(f.directory);
    withDeploymentLease(lease=>{
      process.chdir(g.directory);
      writeFileSync(g.path,"",{mode:0o600});
      assert.throws(()=>lease.assertHeld(),/LEASE_IDENTITY_CHANGED/);
    });
  }finally{
    process.chdir(previous);
    rmSync(f.directory,{recursive:true,force:true});
    rmSync(g.directory,{recursive:true,force:true});
  }
});

function launcherFixture(){
  const f=fixture();
  const scripts=join(f.directory,"scripts");
  mkdirSync(scripts,{mode:0o700});
  const launcher=join(scripts,"production-deployment-lease.py");
  copyFileSync(new URL("../scripts/production-deployment-lease.py",import.meta.url),launcher);
  const log=join(f.directory,"ran");
  const mock=String.raw`set -euo pipefail
[[ "$1" == --held-production-lease ]]
shift
/usr/bin/python3 "$(dirname "$0")/production-deployment-lease.py" assert
if /usr/bin/flock --exclusive --nonblock "$XDG_RUNTIME_DIR/kicad-cloud-production.lock" /usr/bin/true; then exit 91; fi
printf '%s' "$*" > "$XDG_RUNTIME_DIR/ran"
if [[ "$FIXTURE_REPLACE_LOCK" == yes ]]; then
  mv "$XDG_RUNTIME_DIR/kicad-cloud-production.lock" "$XDG_RUNTIME_DIR/old"
  (umask 077; : > "$XDG_RUNTIME_DIR/kicad-cloud-production.lock")
  /usr/bin/python3 "$(dirname "$0")/production-deployment-lease.py" assert
fi
`;
  for(const name of ["bootstrap-production-vps.sh","production-deploy-if-ready.sh"])
    writeFileSync(join(scripts,name),mock);
  let replaceLock=false;
  const launch=(...args:string[])=>spawnSync("/usr/bin/python3",[launcher,...args],{
    env:{...process.env,XDG_RUNTIME_DIR:f.directory,FIXTURE_REPLACE_LOCK:replaceLock?"yes":"no"},encoding:"utf8",timeout:5000
  });
  return {...f,log,launch,replaceLock:()=>{replaceLock=true;}};
}
test("Python production launcher shares the actual TypeScript kernel lease",linux,()=>{
  const f=launcherFixture(),previous=process.cwd();
  try{
    process.chdir(f.directory);
    withDeploymentLease(lease=>{
      lease.assertHeld();
      assert.equal(f.launch("watcher").status,0);
      assert.equal(f.launch("bootstrap","install").status,1);
      assert.equal(existsSync(f.log),false);
    });
    assert.equal(f.launch("bootstrap","preflight").status,0);
    assert.equal(readFileSync(f.log,"utf8"),"preflight");
    assert.equal(contender(f.path),0);
    assert.equal(f.launch("assert").status,1);
  }finally{process.chdir(previous);rmSync(f.directory,{recursive:true,force:true});}
});
test("production launcher refuses unsafe existing file and replaced inode",linux,()=>{
  const f=launcherFixture();
  try{
    writeFileSync(f.path,"sentinel",{mode:0o644});
    assert.equal(f.launch("bootstrap").status,1);
    assert.equal(readFileSync(f.path,"utf8"),"sentinel");
    rmSync(f.path);
    symlinkSync(f.log,f.path);
    assert.equal(f.launch("bootstrap").status,1);
    assert.equal(existsSync(f.log),false);
    rmSync(f.path);
    f.replaceLock();
    assert.equal(f.launch("bootstrap","preflight").status,1);
    assert.equal(existsSync(join(f.directory,"old")),true);
    assert.equal(contender(f.path),0);
  }finally{rmSync(f.directory,{recursive:true,force:true});}
});

test("production launcher accepts only explicit reviewed entrypoint arguments",linux,()=>{
  const f=launcherFixture();
  try{
    const invalid=[
      [],["watcher","--help"],["watcher","--held-production-lease"],
      ["bootstrap","--help"],["bootstrap","preflight","extra"],
      ["bootstrap","install-pr"],["bootstrap","install-pr","0","a".repeat(40)],
      ["bootstrap","preflight-pr","1","g".repeat(40)],
      ["bootstrap","preflight-pr","1","a".repeat(40),"extra"],
      ["bootstrap","--held-production-lease"],["assert","extra"]
    ];
    for(const args of invalid){
      assert.equal(f.launch(...args).status,2,JSON.stringify(args));
      assert.equal(existsSync(f.log),false);
      assert.equal(existsSync(f.path),false);
    }
    assert.equal(f.launch("bootstrap","preflight-pr","42","a".repeat(40)).status,0);
    assert.equal(readFileSync(f.log,"utf8"),"preflight-pr 42 "+"a".repeat(40));
  }finally{rmSync(f.directory,{recursive:true,force:true});}
});
