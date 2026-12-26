import {readFileSync} from "node:fs";
import type {ReactNode} from "react";
import {renderPage} from "./ui-shell.js";

type PublicPage=Readonly<{title:string;summary:string;file:string}>;
/** Policy pages by exact path. The texts are Markdown so that a change is easy to review. */
const pages:Readonly<Record<string,PublicPage>>={
  "/privacy":{title:"Privacy Policy",summary:"What Cloud stores, what only passes through, and how to delete it.",file:"privacy.md"},
  "/terms":{title:"Terms of Service",summary:"The rules for using KiCad MCP Cloud.",file:"terms.md"},
  "/support":{title:"Support",summary:"Where to get help, and the most common tasks.",file:"support.md"}
};
const inlinePattern=/\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;

function inline(text:string):ReactNode[]{
  const nodes:ReactNode[]=[];
  let end=0;
  for(const match of text.matchAll(inlinePattern)){
    nodes.push(text.slice(end,match.index));
    end=match.index+match[0].length;
    const key=match.index;
    if(match[1]!==undefined)nodes.push(<strong key={key}>{match[1]}</strong>);
    else if(match[2]!==undefined)nodes.push(<code key={key}>{match[2]}</code>);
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
const rendered=new Map(Object.entries(pages).map(([path,page])=>{
  const text=readFileSync(new URL("../assets/legal/"+page.file,import.meta.url),"utf8");
  return [path,text.replaceAll("\r\n","\n").trim().split(/\n{2,}/)] as const;
}));

/** The finished page for an exact public path, or null for any other path. */
export function renderPublicPage(path:string):string|null{
  const page=Object.hasOwn(pages,path)?pages[path]:undefined;
  const blocks=rendered.get(path);
  if(!page||!blocks)return null;
  return renderPage({title:page.title,kind:"policy",canonicalPath:path,summary:page.summary,
    children:<article className="card policy">{blocks.map(block)}</article>});
}
