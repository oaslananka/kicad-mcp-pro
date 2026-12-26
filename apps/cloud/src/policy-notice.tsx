/** The policies promise a notice in Cloud after a material change. Update both dates with the next one. */
const CHANGED_ON="26 December 2026";
const SHOWN_UNTIL=Date.UTC(2027,0,26);

export function PolicyNotice({now=Date.now()}:Readonly<{now?:number}>){
  if(now>=SHOWN_UNTIL)return null;
  return <p className="output-notice">The <a href="/terms">Terms</a> and the <a href="/privacy">Privacy Policy</a> changed
    on {CHANGED_ON}. They now explain how paid plans work, if Cloud offers them.</p>;
}
