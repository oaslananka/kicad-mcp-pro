import {inspectIngressTopology} from "./ingress-topology.js";
import {readIngressContainer,readIngressNetwork} from "./ingress-inventory.js";

const args=process.argv.slice(2);
const expected=["--app","--proxy","--network","--expected-peer"];
const values=new Map<string,string>();
let invalid=args.length!==expected.length*2;
for(let i=0;i<args.length;i+=2){
  const key=args[i],value=args[i+1];
  if(!expected.includes(key)||!value||values.has(key)||
     !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(value))invalid=true;
  if(key&&value)values.set(key,value);
}
if(expected.some(key=>!values.has(key)))invalid=true;
if(invalid){
  process.stderr.write("Usage: npm run ingress:preflight -- --app APP --proxy PROXY --network PRIVATE_NETWORK --expected-peer FIXED_IP\n");
  process.exitCode=2;
}else{
  try{
    const app=values.get("--app")!,proxy=values.get("--proxy")!;
    const appSnapshot=readIngressContainer(app);
    const proxySnapshot=readIngressContainer(proxy);
    const networkNames=[...new Set(Object.keys(appSnapshot.NetworkSettings.Networks)
      .concat(values.get("--network")!))];
    const networks=networkNames.map(name=>readIngressNetwork(name));
    const result=inspectIngressTopology({
      app:appSnapshot,proxy:proxySnapshot,networks,
      privateNetwork:values.get("--network")!,
      expectedProxyIp:values.get("--expected-peer")!
    });
    process.stdout.write(JSON.stringify(result)+"\n");
    if(result.verdict!=="PREREQUISITES_MET")process.exitCode=1;
  }catch{
    // No Docker error/command/config/network dumps or secret exposure.
    process.stderr.write("Ingress topology inspection unavailable; release gate BLOCKED\n");
    process.exitCode=1;
  }
}
