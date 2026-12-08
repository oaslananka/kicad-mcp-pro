import assert from "node:assert/strict";
import {test} from "node:test";
import {mkdtempSync,rmSync,chmodSync,renameSync,writeFileSync,symlinkSync} from "node:fs";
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
