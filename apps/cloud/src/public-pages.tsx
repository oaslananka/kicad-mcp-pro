import {readFileSync} from "node:fs";
import type {ReactNode} from "react";
import {renderPage} from "./ui-shell.js";

type PublicPage=Readonly<{title:string;summary:string;text:string}>;
/** Policy pages by exact path. The texts are Markdown so that a change is easy to review. */
const pages:ReadonlyMap<string,PublicPage>=new Map([
  ["/privacy",{title:"Privacy Policy",
    summary:"What Cloud stores, what only passes through, and how to delete it.",
    text:readFileSync(new URL("../assets/legal/privacy.md",import.meta.url),"utf8")}],
  ["/terms",{title:"Terms of Service",
    summary:"The rules for using KiCad MCP Cloud.",
    text:readFileSync(new URL("../assets/legal/terms.md",import.meta.url),"utf8")}],
  ["/support",{title:"Support",
    summary:"Where to get help, and the most common tasks.",
    text:readFileSync(new URL("../assets/legal/support.md",import.meta.url),"utf8")}]
]);
const inlinePattern=/\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;

function inline(text:string):ReactNode[]{
  const nodes:ReactNode[]=[];
  let end=0;
  for(const match of text.matchAll(inlinePattern)){
    nodes.push(text.slice(end,match.index));
    end=match.index+match[0].length;
    const key=match.index;
    if(match[1])nodes.push(<strong key={key}>{match[1]}</strong>);
    else if(match[2])nodes.push(<code key={key}>{match[2]}</code>);
    else nodes.push(<a key={key} href={match[4]}>{match[3]}</a>);
  }
  nodes.push(text.slice(end));
  return nodes;
}
function cells(row:string):string[]{
  return row.split("|").slice(1,-1).map(cell=>cell.trim());
}
function block(text:string,key:number):ReactNode{
  const lines=text.split("\n");
  if(text.startsWith("## "))return <h2 key={key}>{inline(text.slice(3))}</h2>;
  if(text.startsWith("- "))return <ul key={key}>{lines.map(line=><li key={line}>{inline(line.slice(2))}</li>)}</ul>;
  if(text.startsWith("|")){
    const [head="",,...body]=lines;
    return <div className="policy-table" key={key}><table>
      <thead><tr>{cells(head).map(cell=><th scope="col" key={cell}>{cell}</th>)}</tr></thead>
      <tbody>{body.map(row=><tr key={row}>{cells(row).map(cell=><td key={cell}>{inline(cell)}</td>)}</tr>)}</tbody>
    </table></div>;
  }
  return <p key={key}>{lines.flatMap((line,index)=>index?[<br key={"b"+index}/>,...inline(line)]:inline(line))}</p>;
}
function blocks(text:string):string[]{
  return text.replaceAll("\r\n","\n").trim().split(/\n{2,}/);
}

/** The finished page for an exact public path, or null for any other path. */
export function renderPublicPage(path:string):string|null{
  const page=pages.get(path);
  if(!page)return null;
  return renderPage({title:page.title,kind:"policy",canonicalPath:path,summary:page.summary,
    children:<article className="card policy">{blocks(page.text).map(block)}</article>});
}
