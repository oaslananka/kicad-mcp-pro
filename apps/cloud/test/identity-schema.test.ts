import assert from "node:assert/strict";
import {execFile} from "node:child_process";
import {mkdir,mkdtemp,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import path from "node:path";
import {test} from "node:test";
import {fileURLToPath} from "node:url";
import {promisify} from "node:util";
import type {Pool} from "pg";
import {inIsolatedDatabase} from "./isolated-db.js";

const database=process.env.TEST_DATABASE_URL;
const script=fileURLToPath(new URL("../scripts/compile-identity-schema.ts",import.meta.url));
// The first line only names the Better Auth version that generated the file.
const statements=(sql:string)=>sql.replaceAll("\r\n","\n").split("\n").slice(1).join("\n").trim();

test("the installed Better Auth still generates migration 003",{skip:!database},async()=>{
  const directory=await mkdtemp(path.join(tmpdir(),"identity-schema-"));
  try{
    // The script writes db/003_better_auth.pgsql below its working directory.
    await mkdir(path.join(directory,"db"));
    await inIsolatedDatabase(database!,[],async db=>{
      const scoped=(db as Pool&{options:{connectionString:string}}).options.connectionString;
      await promisify(execFile)(process.execPath,
        ["--import",import.meta.resolve("tsx"),script],
        {cwd:directory,env:{...process.env,TEST_DATABASE_URL:scoped},timeout:60_000});
    });
    const generated=statements(await readFile(path.join(directory,"db/003_better_auth.pgsql"),"utf8"));
    const migration=statements(await readFile(new URL("../db/003_better_auth.pgsql",import.meta.url),"utf8"));
    assert.match(generated,/create table "users"/);
    assert.equal(generated,migration);
  }finally{
    await rm(directory,{recursive:true,force:true});
  }
});
