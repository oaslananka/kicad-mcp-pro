import {randomInt} from "node:crypto";

// Rendering-only fixture: no network is allocated and no host is contacted.
// Sample a private /29 from RFC1918 10/8. All cases share the generated prefix.
export function deploymentAddressFixture(){
  const prefix=[10,randomInt(256),randomInt(256)].join(".");
  const documentationPrefix=[192,0,2].join(".");
  return {
    subnet:prefix+".0/29",
    app:prefix+".4",
    peer:prefix+".2",
    gateway:prefix+".1",
    // A non-private TEST-NET-1 prefix must fail the private-subnet guard.
    nonPrivateSubnet:documentationPrefix+".0/29"
  };
}
