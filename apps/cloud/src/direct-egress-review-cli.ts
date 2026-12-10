import {inspectDirectEgressReview} from "./direct-egress-review.js";
import {collectDirectEgressReview} from "./ingress-inventory.js";

const fields=["--app","--proxy","--db","--network","--database-network",
  "--app-egress","--proxy-egress","--expected-app","--expected-peer"];
function parseArgs(args:string[]):Map<string,string>|null{
  if(args.length!==fields.length*2)return null;
  const values=new Map<string,string>();
  const entries=args.values();
  for(const key of entries){
    const value=entries.next().value;
    if(!fields.includes(key)||values.has(key)||!value||
       !/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/.test(value))return null;
    values.set(key,value);
  }
  return values;
}
function required(values:Map<string,string>,key:string):string{
  const value=values.get(key);
  if(!value)throw new Error("MISSING_REVIEW_ARGUMENT");
  return value;
}
const values=parseArgs(process.argv.slice(2));
if(!values){
  process.stderr.write("Usage: node --import tsx src/direct-egress-review-cli.ts "+
    fields.map(field=>field+" VALUE").join(" ")+"\n");
  process.exitCode=2;
}else{
  try{
    const report=inspectDirectEgressReview(collectDirectEgressReview({
      app:required(values,"--app"),proxy:required(values,"--proxy"),database:required(values,"--db"),
      privateNetwork:required(values,"--network"),databaseNetwork:required(values,"--database-network"),
      appEgress:required(values,"--app-egress"),proxyEgress:required(values,"--proxy-egress"),
      expectedAppIp:required(values,"--expected-app"),expectedProxyIp:required(values,"--expected-peer")
    }));
    process.stdout.write(JSON.stringify(report)+"\n");
    if(report.verdict==="BLOCKED")process.exitCode=1;
  }catch{
    process.stderr.write("Direct egress review inventory unavailable; BLOCKED\n");
    process.exitCode=1;
  }
}
