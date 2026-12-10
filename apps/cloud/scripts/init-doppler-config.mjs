#!/usr/bin/env node
// Prepare the Doppler config for a new Cloud host. Run ON the target Linux
// device with YOUR (write-capable) Doppler login, not the VPS read-only token.
// Dry run unless --apply is given. Existing Doppler values are never changed.
import {readFileSync} from "node:fs";
import {hostname} from "node:os";
import {initDopplerCli} from "./deploy-automation-lib.mjs";

process.exitCode=await initDopplerCli({
  argv:process.argv.slice(2),platform:process.platform,env:process.env,
  readHost:()=>({hostname:hostname(),machineId:readFileSync("/etc/machine-id","utf8")}),
  log:(line,level)=>(level==="error"?console.error:console.log)(line)
});
