#!/usr/bin/env node
// Prepare the Doppler config for a new Cloud host. Run ON the target Linux
// device with YOUR (write-capable) Doppler login, not the VPS read-only token.
// Dry run unless --apply is given. Existing Doppler values are never changed.
import {readFileSync} from "node:fs";
import {hostname,platform} from "node:os";
import {parseArgs} from "node:util";
import {applyDopplerPlan,planDopplerConfig} from "./deploy-automation-lib.mjs";

const USAGE=`Usage: node scripts/init-doppler-config.mjs --origin https://HOST --project P --config C [--network NAME] [--apply]`;
try{
  const {values}=parseArgs({options:{origin:{type:"string"},project:{type:"string"},
    config:{type:"string"},network:{type:"string"},apply:{type:"boolean",default:false}},strict:true});
  if(!values.origin||!values.project||!values.config){console.error(USAGE);process.exit(2);}
  if(platform()!=="linux")throw new Error("LINUX_DEPLOY_TARGET_REQUIRED (run this on the target device)");
  if(process.env.DOPPLER_TOKEN)
    throw new Error("UNSET_DOPPLER_TOKEN (use your own `doppler login`, not a read-only service token)");
  const plan=await planDopplerConfig({origin:values.origin,project:values.project,config:values.config,
    host:{hostname:hostname(),machineId:readFileSync("/etc/machine-id","utf8")},
    ...(values.network?{network:values.network}:{})});
  console.log(plan.describe());
  if(!values.apply){
    console.log("\nDry run: nothing was written. Re-run with --apply to store these values.");
  }else{
    await applyDopplerPlan(plan);
    console.log(`\nStored ${plan.entries.length} value(s) in Doppler. Secret values were not printed.`);
    console.log("Next: create the GitHub OAuth app with the callback URL above, store its id/secret in Doppler,");
    console.log("then run scripts/provision-cloudflare-tunnel.mjs for the tunnel and DNS route.");
  }
}catch(error){
  console.error("init-doppler-config: "+(error instanceof Error?error.message:"FAILED"));
  process.exit(1);
}
