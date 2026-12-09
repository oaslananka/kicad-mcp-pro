#!/usr/bin/env node
// Create or reuse a dedicated, remotely managed Cloudflare Tunnel, route the
// public hostname to the pinned app IP and store the tunnel token in Doppler.
// Dry run unless --apply is given. The Cloudflare API token comes only from
// CLOUDFLARE_API_TOKEN (needs: Account > Cloudflare Tunnel > Edit, Zone > DNS > Edit,
// Zone > Zone > Read). PUBLIC_ORIGIN and KICAD_TUNNEL_APP_IP are read from the
// environment: doppler run -p P -c C -- node scripts/provision-cloudflare-tunnel.mjs ...
import {provisionCli} from "./deploy-automation-lib.mjs";

process.exitCode=await provisionCli({
  argv:process.argv.slice(2),env:process.env,
  log:(line,level)=>(level==="error"?console.error:console.log)(line)
});
