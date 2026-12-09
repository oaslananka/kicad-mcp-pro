#!/usr/bin/env node
// Create or reuse a dedicated, remotely managed Cloudflare Tunnel, route the
// public hostname to the pinned app IP and store the tunnel token in Doppler.
// Dry run unless --apply is given. The Cloudflare API token comes only from
// CLOUDFLARE_API_TOKEN (needs: Account > Cloudflare Tunnel > Edit, Zone > DNS > Edit,
// Zone > Zone > Read). PUBLIC_ORIGIN and KICAD_TUNNEL_APP_IP are read from the
// environment, so run it as: doppler run -p P -c C -- node scripts/provision-cloudflare-tunnel.mjs ...
import {parseArgs} from "node:util";
import {dopplerTokenStore,provisionTunnel} from "./deploy-automation-lib.mjs";

const USAGE=`Usage: CLOUDFLARE_API_TOKEN=... doppler run -p P -c C -- node scripts/provision-cloudflare-tunnel.mjs --account-id A --zone-id Z --doppler-project P --doppler-config C [--name TUNNEL] [--apply]`;
try{
  const {values}=parseArgs({options:{"account-id":{type:"string"},"zone-id":{type:"string"},
    "doppler-project":{type:"string"},"doppler-config":{type:"string"},name:{type:"string"},
    origin:{type:"string"},"app-ip":{type:"string"},apply:{type:"boolean",default:false}},strict:true});
  if(!values["account-id"]||!values["zone-id"]||!values["doppler-project"]||!values["doppler-config"]){
    console.error(USAGE);process.exit(2);
  }
  const report=await provisionTunnel({
    origin:values.origin??process.env.PUBLIC_ORIGIN,
    appIp:values["app-ip"]??process.env.KICAD_TUNNEL_APP_IP,
    accountId:values["account-id"],zoneId:values["zone-id"],
    apiToken:process.env.CLOUDFLARE_API_TOKEN,tunnelName:values.name,apply:values.apply,
    store:dopplerTokenStore({project:values["doppler-project"],config:values["doppler-config"]})
  });
  console.log(report.plan.map(line=>"  - "+line).join("\n"));
  console.log(report.applied
    ?"\nApplied. The tunnel token is stored in Doppler and was not printed."
    :"\nDry run: Cloudflare was only read. Re-run with --apply to make these changes.");
}catch(error){
  console.error("provision-cloudflare-tunnel: "+(error instanceof Error?error.message:"FAILED"));
  process.exit(1);
}
