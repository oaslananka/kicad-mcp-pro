import {inspectDirectEgressReview} from "./direct-egress-review.js";
import {collectDirectEgressReview} from "./ingress-inventory.js";

const fields=["--app","--proxy","--db","--network","--database-network",
  "--app-egress","--proxy-egress","--expected-app","--expected-peer"];
function parseArgs(args:string[]):Map<string,string>|null{
  if(args.length!==fields.length*2)return null;
  const values=new Map<string,string>();
  for(let i=0;i<args.length;i+=2){
    const key=args[i],value=args[i+1];
    if(!fields.includes(key)||values.has(key)||!value||
       !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(value))return null;
    values.set(key,value);
  }
  return values;
}
const values=parseArgs(process.argv.slice(2));
if(!values){
  process.stderr.write("Usage: node --import tsx src/direct-egress-review-cli.ts "+
    fields.map(field=>field+" VALUE").join(" ")+"\n");
  process.exitCode=2;
}else{
  try{
    const report=inspectDirectEgressReview(collectDirectEgressReview({
      app:values.get("--app")!,proxy:values.get("--proxy")!,database:values.get("--db")!,
      privateNetwork:values.get("--network")!,databaseNetwork:values.get("--database-network")!,
      appEgress:values.get("--app-egress")!,proxyEgress:values.get("--proxy-egress")!,
      expectedAppIp:values.get("--expected-app")!,expectedProxyIp:values.get("--expected-peer")!
    }));
    process.stdout.write(JSON.stringify(report)+"\n");
    if(report.verdict==="BLOCKED")process.exitCode=1;
  }catch{
    process.stderr.write("Direct egress review inventory unavailable; BLOCKED\n");
    process.exitCode=1;
  }
}
