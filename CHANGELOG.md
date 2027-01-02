# Changelog

All notable changes to the `kicad-mcp-pro` Python server will be documented in
this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this package adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Comparison links will be added after the first public component tags are
published.

## [4.44.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.44.0...mcp-server-v4.44.1) (2027-01-02)


### Bug Fixes

* **cloud:** update ws 8.23.2 to patched 8.23.4 ([#2322](https://github.com/oaslananka/kicad-mcp-pro/issues/2322)) ([56ee729](https://github.com/oaslananka/kicad-mcp-pro/commit/56ee7294133045abb7f4e55b9919164c82e4cd88))
* keep active vulnerabilities in private tracking ([#2318](https://github.com/oaslananka/kicad-mcp-pro/issues/2318)) ([867e69f](https://github.com/oaslananka/kicad-mcp-pro/commit/867e69fc4047978e5ba55257857d89a7bc3df087))


### Documentation

* document board-only parity and refill library resolution ([#2323](https://github.com/oaslananka/kicad-mcp-pro/issues/2323)) ([5c241c5](https://github.com/oaslananka/kicad-mcp-pro/commit/5c241c5d18707b1addf3a480cc8b9a9fd6075fb2))

## [4.44.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.43.0...mcp-server-v4.44.0) (2026-12-27)


### Features

* **cloud:** offer output, parts and analysis tools behind a switch, and fix tools that failed in KiCad 10 ([#2315](https://github.com/oaslananka/kicad-mcp-pro/issues/2315)) ([ceb9e02](https://github.com/oaslananka/kicad-mcp-pro/commit/ceb9e02fe3f863e905a564d1d1621c0ea1b47d4a))


### Bug Fixes

* **cloud:** reconnect at once when Cloud renews a session early ([#2316](https://github.com/oaslananka/kicad-mcp-pro/issues/2316)) ([ed25cfa](https://github.com/oaslananka/kicad-mcp-pro/commit/ed25cfa98c193f01a5bf2e396f6c9e31ce5bc208))

## [4.43.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.42.0...mcp-server-v4.43.0) (2026-12-27)


### Features

* **cloud:** prepare placement, routing and more schematic tools as a preview ([#2311](https://github.com/oaslananka/kicad-mcp-pro/issues/2311)) ([e6d03cf](https://github.com/oaslananka/kicad-mcp-pro/commit/e6d03cf7a70ba77e2ff55e7bec1f77efba13ffe5))


### Bug Fixes

* **cloud:** never pair a Windows computer twice during setup ([#2313](https://github.com/oaslananka/kicad-mcp-pro/issues/2313)) ([153c70b](https://github.com/oaslananka/kicad-mcp-pro/commit/153c70b45210893b26fcc8d83e444f4b1b298f55))
* **cloud:** use only the selected project's open board ([#2310](https://github.com/oaslananka/kicad-mcp-pro/issues/2310)) ([cf2214e](https://github.com/oaslananka/kicad-mcp-pro/commit/cf2214e7313aea3e2da6da9a26f4c6361062c656))
* create child sheets safely and report unsent Cloud calls correctly ([#2312](https://github.com/oaslananka/kicad-mcp-pro/issues/2312)) ([9e967e5](https://github.com/oaslananka/kicad-mcp-pro/commit/9e967e5fbea331be310aac454cd052dff5cc09db))


### Documentation

* **cloud:** record the Claude directory appeal ([#2309](https://github.com/oaslananka/kicad-mcp-pro/issues/2309)) ([b790845](https://github.com/oaslananka/kicad-mcp-pro/commit/b790845df6705be389e57bd49947b17f900d0cbf))
* **cloud:** record the Claude directory submission ([#2308](https://github.com/oaslananka/kicad-mcp-pro/issues/2308)) ([30f74a4](https://github.com/oaslananka/kicad-mcp-pro/commit/30f74a4b0c26206e2ed4d4552dd6b76c9aab8230))

## [4.42.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.41.0...mcp-server-v4.42.0) (2026-12-26)


### Features

* **cloud:** add a temporary sign-in for store reviewers, off by default ([#2302](https://github.com/oaslananka/kicad-mcp-pro/issues/2302)) ([f3beeec](https://github.com/oaslananka/kicad-mcp-pro/commit/f3beeec946b2420e79208f7358f86160aeb6c18b))
* **cloud:** limit plans by monthly requests and explain paid plans ([#2305](https://github.com/oaslananka/kicad-mcp-pro/issues/2305)) ([329f393](https://github.com/oaslananka/kicad-mcp-pro/commit/329f393b0679f13905e53da8517aa3e0e67c0da3))
* **cloud:** make the hosted connector ready for the Claude and ChatGPT directories ([#2306](https://github.com/oaslananka/kicad-mcp-pro/issues/2306)) ([aed5014](https://github.com/oaslananka/kicad-mcp-pro/commit/aed5014022aab700609e5681342ac0c0cd784137))
* **cloud:** support account plans with a project limit, off by default ([#2303](https://github.com/oaslananka/kicad-mcp-pro/issues/2303)) ([964610a](https://github.com/oaslananka/kicad-mcp-pro/commit/964610a490762a9aba3e70404d8a3b6c8a6befe0))


### Documentation

* **cloud:** match the documents to the current pages and tools ([#2304](https://github.com/oaslananka/kicad-mcp-pro/issues/2304)) ([f7151a9](https://github.com/oaslananka/kicad-mcp-pro/commit/f7151a9166f75e544c83c3cbd49c1e8139a6b7ae))

## [4.41.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.40.0...mcp-server-v4.41.0) (2026-12-26)


### Features

* **cloud:** prepare the directory packages and fix the deployment check ([#2300](https://github.com/oaslananka/kicad-mcp-pro/issues/2300)) ([73babbd](https://github.com/oaslananka/kicad-mcp-pro/commit/73babbd62e5769af1c3b07bda15e91623ec8258e))
* **cloud:** rebuild the web interface and add a window to the Windows app ([#2299](https://github.com/oaslananka/kicad-mcp-pro/issues/2299)) ([214003b](https://github.com/oaslananka/kicad-mcp-pro/commit/214003b99d1172934a1ecdec96611a5bafe2d9b7))

## [4.40.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.39.0...mcp-server-v4.40.0) (2026-12-26)


### Features

* **cloud:** give every MCP tool a readable title ([#2294](https://github.com/oaslananka/kicad-mcp-pro/issues/2294)) ([c2572e7](https://github.com/oaslananka/kicad-mcp-pro/commit/c2572e733864fc1ab7584a0fcb83392093aa39e6))
* **cloud:** public pages, simpler setup, Windows installer and named tools ([#2297](https://github.com/oaslananka/kicad-mcp-pro/issues/2297)) ([97649ee](https://github.com/oaslananka/kicad-mcp-pro/commit/97649ee729a4d4a5499b97af2baad47bf0153b18))
* **pcb:** sync changed values, place parts exactly and stop Cloud timeouts ([#2296](https://github.com/oaslananka/kicad-mcp-pro/issues/2296)) ([1ca4543](https://github.com/oaslananka/kicad-mcp-pro/commit/1ca4543b1aaa6db613fedb2e7eddc1108e0b029f))


### Bug Fixes

* **cloud:** make the first Approve access click reach the app ([#2292](https://github.com/oaslananka/kicad-mcp-pro/issues/2292)) ([7e9b7cb](https://github.com/oaslananka/kicad-mcp-pro/commit/7e9b7cb7ff3bb5c736ecc5e4008983fd02088d3c))
* **schematic:** keep the file mode when an edit replaces a schematic ([#2293](https://github.com/oaslananka/kicad-mcp-pro/issues/2293)) ([7fff371](https://github.com/oaslananka/kicad-mcp-pro/commit/7fff371af3a1151e164465a1f483d8bddedfd42e))

## [4.39.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.38.2...mcp-server-v4.39.0) (2026-12-25)


### Features

* **cloud:** add a Windows tray app and installer for the Connector ([#2289](https://github.com/oaslananka/kicad-mcp-pro/issues/2289)) ([c1ecb86](https://github.com/oaslananka/kicad-mcp-pro/commit/c1ecb864d56a7eff8ea5dfd1b60dda1f775cff75))
* **cloud:** name the everyday KiCad tools behind the pilot flag ([#2288](https://github.com/oaslananka/kicad-mcp-pro/issues/2288)) ([0a43d96](https://github.com/oaslananka/kicad-mcp-pro/commit/0a43d96fcac017a4cc3d4b715aeaa19c57374fce))

## [4.38.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.38.1...mcp-server-v4.38.2) (2026-12-25)


### Bug Fixes

* **security:** keep simulator input inert and remote tools inside the project ([#2287](https://github.com/oaslananka/kicad-mcp-pro/issues/2287)) ([ff10c04](https://github.com/oaslananka/kicad-mcp-pro/commit/ff10c048a544a370463ed71064219d3f504a6954))

## [4.38.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.38.0...mcp-server-v4.38.1) (2026-12-24)


### Bug Fixes

* **cloud:** accept Gemini's client metadata signing keys ([#2282](https://github.com/oaslananka/kicad-mcp-pro/issues/2282)) ([aeeb9ea](https://github.com/oaslananka/kicad-mcp-pro/commit/aeeb9ea97b76d7021a10c75c1acd0d50c51a887b))
* **cloud:** protect remote edits against runaway and hostile writes ([#2284](https://github.com/oaslananka/kicad-mcp-pro/issues/2284)) ([4c194e1](https://github.com/oaslananka/kicad-mcp-pro/commit/4c194e160c70f6ac50559ec152f02c5c47c3c04d))
* **cloud:** serve hierarchical projects instead of refusing every request ([#2285](https://github.com/oaslananka/kicad-mcp-pro/issues/2285)) ([8227794](https://github.com/oaslananka/kicad-mcp-pro/commit/8227794f341b3330a9d1b36ff31ded9a2dfd45d2))
* **cloud:** unblock first-time pairing, authorization errors and lost project folders ([#2283](https://github.com/oaslananka/kicad-mcp-pro/issues/2283)) ([8e59255](https://github.com/oaslananka/kicad-mcp-pro/commit/8e592554099f5792756254a3bac7b377dfc3ed62))

## [4.38.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.37.1...mcp-server-v4.38.0) (2026-12-24)


### Features

* **cloud:** let a connected agent edit the local project, with backups and undo ([#2278](https://github.com/oaslananka/kicad-mcp-pro/issues/2278)) ([6072576](https://github.com/oaslananka/kicad-mcp-pro/commit/6072576baa010515422e6c70411c8b6bc4a62bdd))
* **cloud:** redesign the project review card ([#2280](https://github.com/oaslananka/kicad-mcp-pro/issues/2280)) ([a17d712](https://github.com/oaslananka/kicad-mcp-pro/commit/a17d712e2976a5331985b73a8a15f63a14c4ac00))


### Bug Fixes

* **cloud:** ask for the edit scope when remote editing is available ([#2279](https://github.com/oaslananka/kicad-mcp-pro/issues/2279)) ([ba5ad5b](https://github.com/oaslananka/kicad-mcp-pro/commit/ba5ad5b33307a35a68b96868ba78f7d0e50b4fd9))
* **cloud:** restore owner remote-editing settings in production deployment ([#2274](https://github.com/oaslananka/kicad-mcp-pro/issues/2274)) ([9da20dc](https://github.com/oaslananka/kicad-mcp-pro/commit/9da20dc0e8d8a3d11d2804aee4bed37f80490ff2))

## [4.37.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.37.0...mcp-server-v4.37.1) (2026-12-23)


### Bug Fixes

* **cloud:** rotate the pinned Cloud write issuer key ([#2276](https://github.com/oaslananka/kicad-mcp-pro/issues/2276)) ([0e7c494](https://github.com/oaslananka/kicad-mcp-pro/commit/0e7c494c12705499ac30883a42b1c3271e007600))

## [4.37.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.36.0...mcp-server-v4.37.0) (2026-12-23)


### Features

* **cloud:** account admin, blocking and deletion ([#2272](https://github.com/oaslananka/kicad-mcp-pro/issues/2272)) ([dbe5ed0](https://github.com/oaslananka/kicad-mcp-pro/commit/dbe5ed0fb4c957ba3b79529a49dcc61356c13ff4))
* **validation:** ask an installed BoardReadyOps for its findings ([#2271](https://github.com/oaslananka/kicad-mcp-pro/issues/2271)) ([9406410](https://github.com/oaslananka/kicad-mcp-pro/commit/940641005e886aa800cf57084a09d846273150f2))

## [4.36.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.35.2...mcp-server-v4.36.0) (2026-12-23)


### Features

* **cloud:** add owner-only admin account list ([#2264](https://github.com/oaslananka/kicad-mcp-pro/issues/2264)) ([e942f64](https://github.com/oaslananka/kicad-mcp-pro/commit/e942f64c2e3d385ae746f53c1485fb1abe0b64c7))
* **cloud:** show the owner Admin link across the workspace ([#2269](https://github.com/oaslananka/kicad-mcp-pro/issues/2269)) ([d5db1ef](https://github.com/oaslananka/kicad-mcp-pro/commit/d5db1ef082c5dce3530ee061b3dbdebedc148b8c))


### Bug Fixes

* **bom:** count every sheet's parts in the release BOM check ([#2267](https://github.com/oaslananka/kicad-mcp-pro/issues/2267)) ([b7622a2](https://github.com/oaslananka/kicad-mcp-pro/commit/b7622a29500fc27ea5befa80beed34f8abd14412))
* **deps:** Pin patched research fixture transitive packages ([#2261](https://github.com/oaslananka/kicad-mcp-pro/issues/2261)) ([860a3bd](https://github.com/oaslananka/kicad-mcp-pro/commit/860a3bdb0983ab4ed8a550648e95a58a762fc62b))
* **routing:** Name the unavailable default FreeRouting image ([#2259](https://github.com/oaslananka/kicad-mcp-pro/issues/2259)) ([f748998](https://github.com/oaslananka/kicad-mcp-pro/commit/f74899854683897321df18c3f1beba52a3291ce7)), closes [#2108](https://github.com/oaslananka/kicad-mcp-pro/issues/2108)
* **runtime:** pin development Python to 3.13.18 ([#2265](https://github.com/oaslananka/kicad-mcp-pro/issues/2265)) ([faad2af](https://github.com/oaslananka/kicad-mcp-pro/commit/faad2af2449d96d3ebf3aa3a53c76c63d7103994))
* **runtime:** pin Node 26.15.1 and 24.24.0 security releases ([#2263](https://github.com/oaslananka/kicad-mcp-pro/issues/2263)) ([dd505ca](https://github.com/oaslananka/kicad-mcp-pro/commit/dd505cabcb64a292b209e5606ebd636b9442785e))
* **validation:** refill probe finds local libraries and new zone ids ([#2266](https://github.com/oaslananka/kicad-mcp-pro/issues/2266)) ([bcd0c32](https://github.com/oaslananka/kicad-mcp-pro/commit/bcd0c321ae500cdf166f6c740e2db7d36e547138))


### Documentation

* Align license and Scorecard notes with current main ([#2260](https://github.com/oaslananka/kicad-mcp-pro/issues/2260)) ([ae839c7](https://github.com/oaslananka/kicad-mcp-pro/commit/ae839c721a24bfe1f82d7f713326969dd4a905f1))

## [4.35.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.35.1...mcp-server-v4.35.2) (2026-12-22)


### Bug Fixes

* **cloud:** update the better-auth packages together to 1.7.30 ([#2255](https://github.com/oaslananka/kicad-mcp-pro/issues/2255)) ([b4f8a6a](https://github.com/oaslananka/kicad-mcp-pro/commit/b4f8a6ab1c3070466c7d7278a0fe5c3e1470a0b9))
* **deps:** update all non-major dependencies ([#2243](https://github.com/oaslananka/kicad-mcp-pro/issues/2243)) ([35273a2](https://github.com/oaslananka/kicad-mcp-pro/commit/35273a277e08a9d3c0577b0d72e91e644884ac15))

## [4.35.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.35.0...mcp-server-v4.35.1) (2026-12-22)


### Bug Fixes

* refuse silent-loss IPC updates for tables and reference points ([#2242](https://github.com/oaslananka/kicad-mcp-pro/issues/2242)) ([a7e0b2a](https://github.com/oaslananka/kicad-mcp-pro/commit/a7e0b2a524af40812ec3eafde0e613d3d8c8b8e6))

## [4.35.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.34.0...mcp-server-v4.35.0) (2026-12-22)


### Features

* **pcb:** add pcb_add_copper_file headless track and via tool ([#2235](https://github.com/oaslananka/kicad-mcp-pro/issues/2235)) ([ced0bdb](https://github.com/oaslananka/kicad-mcp-pro/commit/ced0bdbc6c3a4ceea1b25d0dee4530ae37c5bf2d))


### Bug Fixes

* **pcb:** list file-backed PCB writers without a live KiCad editor ([#2238](https://github.com/oaslananka/kicad-mcp-pro/issues/2238)) ([3228c05](https://github.com/oaslananka/kicad-mcp-pro/commit/3228c052ff8c07151dbcc40d9486256d1a2d40f5))


### Documentation

* **security:** record the unreleased Pillow ImageMath fix ([#2240](https://github.com/oaslananka/kicad-mcp-pro/issues/2240)) ([ace7fdd](https://github.com/oaslananka/kicad-mcp-pro/commit/ace7fddcd62c320f599ab4e37d35b42bdce68c95))

## [4.34.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.33.1...mcp-server-v4.34.0) (2026-12-21)


### Features

* **pcb:** add file-backed pcb_set_board_outline_file tool ([#2234](https://github.com/oaslananka/kicad-mcp-pro/issues/2234)) ([f5cf917](https://github.com/oaslananka/kicad-mcp-pro/commit/f5cf917bfce58eadb6c1a650d79310cb4b026e0a))


### Bug Fixes

* **cloud:** stop project workers inheriting ambient KiCad IPC credentials ([#2232](https://github.com/oaslananka/kicad-mcp-pro/issues/2232)) ([1d94fbf](https://github.com/oaslananka/kicad-mcp-pro/commit/1d94fbf69c17f8ad49485348ab725e8d01e71861)), closes [#2208](https://github.com/oaslananka/kicad-mcp-pro/issues/2208)

## [4.33.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.33.0...mcp-server-v4.33.1) (2026-12-21)


### Bug Fixes

* **security:** refuse in-project symlinks at the variants sidecar ([#2227](https://github.com/oaslananka/kicad-mcp-pro/issues/2227)) ([f3ee32f](https://github.com/oaslananka/kicad-mcp-pro/commit/f3ee32ff8a403452fb1ca8a17a633370cdebde29))

## [4.33.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.32.3...mcp-server-v4.33.0) (2026-12-20)


### Features

* **cloud:** restrict sign-in to an allowlist of verified e-mail addresses ([#2216](https://github.com/oaslananka/kicad-mcp-pro/issues/2216)) ([80adabc](https://github.com/oaslananka/kicad-mcp-pro/commit/80adabc4329e82d8d1b5107a7253e2161a12d2f6))

## [4.32.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.32.2...mcp-server-v4.32.3) (2026-12-19)


### Bug Fixes

* **mcpb:** confine bundle to a chosen workspace and correct listing license ([#2214](https://github.com/oaslananka/kicad-mcp-pro/issues/2214)) ([a845ce7](https://github.com/oaslananka/kicad-mcp-pro/commit/a845ce79d2f73dbc68f349db9a1a8c61374c78f8))


### Documentation

* **cloud:** add read-only acceptance gate and drop unverified write claim ([#2213](https://github.com/oaslananka/kicad-mcp-pro/issues/2213)) ([a63d75d](https://github.com/oaslananka/kicad-mcp-pro/commit/a63d75d10be449846e0b33c2fff82daf4debb705))

## [4.32.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.32.1...mcp-server-v4.32.2) (2026-12-19)


### Bug Fixes

* **cloud:** guide safe recovery for missing Windows project selection ([#2202](https://github.com/oaslananka/kicad-mcp-pro/issues/2202)) ([a85a7a4](https://github.com/oaslananka/kicad-mcp-pro/commit/a85a7a4335c9e3d7a411087b9cb199c59bd2eeff))
* **cloud:** reject duplicate device enrollment in Windows owner UI ([#1944](https://github.com/oaslananka/kicad-mcp-pro/issues/1944)) ([#2201](https://github.com/oaslananka/kicad-mcp-pro/issues/2201)) ([b6edfb5](https://github.com/oaslananka/kicad-mcp-pro/commit/b6edfb51e6b08f21629c7d2ec3682b117dd08273))
* **onboarding:** reject unexpected MCP tools in readonly quickstart ([#2205](https://github.com/oaslananka/kicad-mcp-pro/issues/2205)) ([b750785](https://github.com/oaslananka/kicad-mcp-pro/commit/b7507851d476e514c323b6a0a3f57923ca125402))
* **policy:** preserve owner always-bypass in ruleset records ([#2200](https://github.com/oaslananka/kicad-mcp-pro/issues/2200)) ([ba92970](https://github.com/oaslananka/kicad-mcp-pro/commit/ba92970ffbd2ec5ac1c284fd99d36e933199e043))
* **routing:** preserve curved copper arc and track clearances ([#1394](https://github.com/oaslananka/kicad-mcp-pro/issues/1394)) ([#2206](https://github.com/oaslananka/kicad-mcp-pro/issues/2206)) ([976e0d6](https://github.com/oaslananka/kicad-mcp-pro/commit/976e0d6c20d4b852b47a7908a6f789014f78340f))
* **security:** patch dev semver and fixture tag extraction ([#2198](https://github.com/oaslananka/kicad-mcp-pro/issues/2198)) ([6ee56fd](https://github.com/oaslananka/kicad-mcp-pro/commit/6ee56fd5c20c61c76421a5ae772dda10c540dc38))
* **security:** refuse committed symlinks in design-spec, freerouting and simulation writers ([#2212](https://github.com/oaslananka/kicad-mcp-pro/issues/2212)) ([abf3d7b](https://github.com/oaslananka/kicad-mcp-pro/commit/abf3d7b62f5f45ca910d102ebe6ac7e9c0b3f972))


### Documentation

* **agents:** avoid premature OpenCode MCP reload on cold start ([#2203](https://github.com/oaslananka/kicad-mcp-pro/issues/2203)) ([a1dfd7a](https://github.com/oaslananka/kicad-mcp-pro/commit/a1dfd7a8224a82df111d395065f96de54073292c))

## [4.32.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.32.0...mcp-server-v4.32.1) (2026-12-16)


### Bug Fixes

* **agents:** align public workspace example and onboarding evidence ([#2193](https://github.com/oaslananka/kicad-mcp-pro/issues/2193)) ([3612225](https://github.com/oaslananka/kicad-mcp-pro/commit/3612225c14887f1ae5a267be5fbad8809fea223d))
* **cloud:** verify deployment and rollback image health ([#2194](https://github.com/oaslananka/kicad-mcp-pro/issues/2194)) ([6d7159e](https://github.com/oaslananka/kicad-mcp-pro/commit/6d7159e538b4fd39c0f6afcf84f619ebe3179928))
* **pcb:** refuse known lossy footprint resubmissions ([#1946](https://github.com/oaslananka/kicad-mcp-pro/issues/1946), [#1954](https://github.com/oaslananka/kicad-mcp-pro/issues/1954), [#1964](https://github.com/oaslananka/kicad-mcp-pro/issues/1964)) ([#2192](https://github.com/oaslananka/kicad-mcp-pro/issues/2192)) ([7380198](https://github.com/oaslananka/kicad-mcp-pro/commit/738019877e4c8873293c709fa43b1868ac4af258))
* **routing:** validate all one-via obstacle snapshots ([#2195](https://github.com/oaslananka/kicad-mcp-pro/issues/2195)) ([134d01d](https://github.com/oaslananka/kicad-mcp-pro/commit/134d01d6a8de18d8eb069c0c371ed1d602acf3c4))

## [4.32.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.31.2...mcp-server-v4.32.0) (2026-12-16)


### Features

* **ui:** refine local workspace appearance and theme controls ([#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)) ([#2190](https://github.com/oaslananka/kicad-mcp-pro/issues/2190)) ([b8cdccb](https://github.com/oaslananka/kicad-mcp-pro/commit/b8cdccb6b769909e6e25b92017ac858d8d7dd287))


### Bug Fixes

* **apps:** report uploaded project evidence without false passes ([#412](https://github.com/oaslananka/kicad-mcp-pro/issues/412)) ([#2189](https://github.com/oaslananka/kicad-mcp-pro/issues/2189)) ([22f2df4](https://github.com/oaslananka/kicad-mcp-pro/commit/22f2df45b43e9e95e0165e251c20518fe074527f))
* **cloud:** preserve reviewed host isolation through startup ([#2056](https://github.com/oaslananka/kicad-mcp-pro/issues/2056)) ([#2188](https://github.com/oaslananka/kicad-mcp-pro/issues/2188)) ([303a7e1](https://github.com/oaslananka/kicad-mcp-pro/commit/303a7e1218cb1449645ff158f738e0a122658be8))
* **export:** validate native board statistics JSON ([#2185](https://github.com/oaslananka/kicad-mcp-pro/issues/2185)) ([#2186](https://github.com/oaslananka/kicad-mcp-pro/issues/2186)) ([7a39b1b](https://github.com/oaslananka/kicad-mcp-pro/commit/7a39b1b842b462767099613b4c472fe75edc402b))
* **onboarding:** bind client consent to reviewed launch plan ([#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)) ([#2187](https://github.com/oaslananka/kicad-mcp-pro/issues/2187)) ([2513644](https://github.com/oaslananka/kicad-mcp-pro/commit/2513644dbc23676edbb3b740229f035f0dc6791c))

## [4.31.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.31.1...mcp-server-v4.31.2) (2026-12-16)


### Bug Fixes

* **cloud:** attest reviewed environment and bound file identities ([#2179](https://github.com/oaslananka/kicad-mcp-pro/issues/2179)) ([377414a](https://github.com/oaslananka/kicad-mcp-pro/commit/377414a47d16487da713d98794e15f563b46a427))
* **onboarding:** pin quickstart MCP runtime to the running CLI ([#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)) ([#2182](https://github.com/oaslananka/kicad-mcp-pro/issues/2182)) ([140b81b](https://github.com/oaslananka/kicad-mcp-pro/commit/140b81b0acc2c561a36776e24dd8181f48b0bec9))
* **onboarding:** verify effective MCP runtime in quickstart ([#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)) ([#2184](https://github.com/oaslananka/kicad-mcp-pro/issues/2184)) ([0aba424](https://github.com/oaslananka/kicad-mcp-pro/commit/0aba42445985cbded4e6fa6dd6c012e7880b02d0))

## [4.31.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.31.0...mcp-server-v4.31.1) (2026-12-15)


### Bug Fixes

* **export:** complete gated assembly package ODB++ export ([#2177](https://github.com/oaslananka/kicad-mcp-pro/issues/2177)) ([eee4cd7](https://github.com/oaslananka/kicad-mcp-pro/commit/eee4cd7eb133221b2197b27e77b8c00c7dec013d))
* **setup:** preserve OpenCode v1 MCP launch command ([#2176](https://github.com/oaslananka/kicad-mcp-pro/issues/2176)) ([4fa7112](https://github.com/oaslananka/kicad-mcp-pro/commit/4fa71126846ca7504cedfae4744f5a85f601889e))
* **web:** make dashboard tabs keyboard accessible ([#2175](https://github.com/oaslananka/kicad-mcp-pro/issues/2175)) ([4bc4c2f](https://github.com/oaslananka/kicad-mcp-pro/commit/4bc4c2f1f2f98112330d742a5a7110deef6dc81e))

## [4.31.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.30.4...mcp-server-v4.31.0) (2026-12-15)


### Features

* **eval:** qualify copper zone operations in private PCB transport ([#2169](https://github.com/oaslananka/kicad-mcp-pro/issues/2169)) ([4435a40](https://github.com/oaslananka/kicad-mcp-pro/commit/4435a404dec56a1e9b1c7ca81821873f46f51fe8)), contributes to [#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)
* **validation:** bound ERC/DRC report responses and verify saved continuation ([#2162](https://github.com/oaslananka/kicad-mcp-pro/issues/2162)) ([83a5ff0](https://github.com/oaslananka/kicad-mcp-pro/commit/83a5ff06d6852032e07279472ed515c75c438a50))


### Bug Fixes

* **agents:** validate complete reviewed example environment ([#2168](https://github.com/oaslananka/kicad-mcp-pro/issues/2168)) ([8c7b514](https://github.com/oaslananka/kicad-mcp-pro/commit/8c7b514fc1d89d08e647fb0407c6543f20359bd1)), contributes to [#1219](https://github.com/oaslananka/kicad-mcp-pro/issues/1219)
* **dfm:** report definite saved routing profile violations without IPC ([#2160](https://github.com/oaslananka/kicad-mcp-pro/issues/2160)) ([19e8d79](https://github.com/oaslananka/kicad-mcp-pro/commit/19e8d79d18f8a7ee8c50cb17cb415450050a4edf))
* **eval:** constrain reviewed reference launch environment ([#2167](https://github.com/oaslananka/kicad-mcp-pro/issues/2167)) ([0d4476d](https://github.com/oaslananka/kicad-mcp-pro/commit/0d4476d1ceb0eb8368252f0b7d7fe5af4180603e)), contributes to [#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)
* **eval:** verify physical pad multiplicity in native handoff ([#2170](https://github.com/oaslananka/kicad-mcp-pro/issues/2170)) ([23c7ac8](https://github.com/oaslananka/kicad-mcp-pro/commit/23c7ac8a9fdd28875bbe5557876938a3f2c73deb)), contributes to [#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)
* **pcb:** parse direct footprint placement independent of formatting ([#2158](https://github.com/oaslananka/kicad-mcp-pro/issues/2158)) ([dfab3e6](https://github.com/oaslananka/kicad-mcp-pro/commit/dfab3e67e1a39e918305e3f6e6a64a4a56d85212))
* **placement:** resolve crystal companion from exact shared nets ([#2165](https://github.com/oaslananka/kicad-mcp-pro/issues/2165)) ([0755a28](https://github.com/oaslananka/kicad-mcp-pro/commit/0755a2889ffc39b5dcee6f3f96869d7c765b9e8f)), closes [#2072](https://github.com/oaslananka/kicad-mcp-pro/issues/2072)
* **quality:** detect schematic pin text and missing critical-net evidence ([#2166](https://github.com/oaslananka/kicad-mcp-pro/issues/2166)) ([fcdfc33](https://github.com/oaslananka/kicad-mcp-pro/commit/fcdfc3349db3d1427ca091eac198dc8b9e9bcc29))
* **schematic:** resolve native symbol directories and require embedded definitions ([#2163](https://github.com/oaslananka/kicad-mcp-pro/issues/2163)) ([bde8183](https://github.com/oaslananka/kicad-mcp-pro/commit/bde81831e60188e26cb637e848ba1ea351a04aba))
* **validation:** recognize proven direct global-label connectivity ([#2154](https://github.com/oaslananka/kicad-mcp-pro/issues/2154)) ([926c75d](https://github.com/oaslananka/kicad-mcp-pro/commit/926c75dd3c9c3d8b26828b4373a4864251b8b976))
* **validation:** use qualified courtyard contours for overlap checks ([#2155](https://github.com/oaslananka/kicad-mcp-pro/issues/2155)) ([0bffbb2](https://github.com/oaslananka/kicad-mcp-pro/commit/0bffbb25795d0bb3846c31948faca456986c2a5e))
* **variants:** verify native declarations and repeated-instance identity ([#2164](https://github.com/oaslananka/kicad-mcp-pro/issues/2164)) ([9670079](https://github.com/oaslananka/kicad-mcp-pro/commit/9670079334b824434f43cbc0552753e943b8ca10))
* **web:** preserve MCP execution failure status ([#2173](https://github.com/oaslananka/kicad-mcp-pro/issues/2173)) ([f61c6cd](https://github.com/oaslananka/kicad-mcp-pro/commit/f61c6cd3128274d32178df20c89cac3db6d19bd0)), contributes to [#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)
* **web:** preserve MCP tool schema aliases in dashboard ([#2171](https://github.com/oaslananka/kicad-mcp-pro/issues/2171)) ([e819209](https://github.com/oaslananka/kicad-mcp-pro/commit/e81920973207b71215b49069746c9061f8364fd4)), contributes to [#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)
* **web:** validate dashboard tool arguments without execution ([#2172](https://github.com/oaslananka/kicad-mcp-pro/issues/2172)) ([f5f973f](https://github.com/oaslananka/kicad-mcp-pro/commit/f5f973fd55e561725629639ab08ab4f3fc9dc83b)), contributes to [#1644](https://github.com/oaslananka/kicad-mcp-pro/issues/1644)

### Security

* **pcb:** Correct selected-board design-rule inspection and strengthen file validation. ([d9062bf](https://github.com/oaslananka/kicad-mcp-pro/commit/d9062bf83986a1168752df60870289d99fb73e4d))

## [4.30.4](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.30.3...mcp-server-v4.30.4) (2026-12-14)


### Bug Fixes

* **dfm:** preserve saved PTH audit without live IPC ([#2150](https://github.com/oaslananka/kicad-mcp-pro/issues/2150)) ([583fa63](https://github.com/oaslananka/kicad-mcp-pro/commit/583fa638caa06e900297ef3f15352de503eda3ea))
* **setup:** diagnose missing and ambiguous OpenCode entries ([#2152](https://github.com/oaslananka/kicad-mcp-pro/issues/2152)) ([ca53a4a](https://github.com/oaslananka/kicad-mcp-pro/commit/ca53a4a86ca8e2e1a5ae248c2848b73a24eff2e8))
* **validation:** distinguish sign-off from manufacturing approval ([#2147](https://github.com/oaslananka/kicad-mcp-pro/issues/2147)) ([31e6c04](https://github.com/oaslananka/kicad-mcp-pro/commit/31e6c04c235aa72ab72e4d7e77a4b21307fec48c))

## [4.30.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.30.2...mcp-server-v4.30.3) (2026-12-14)


### Bug Fixes

* **evals:** reject dirty reviewed benchmark inputs ([#2143](https://github.com/oaslananka/kicad-mcp-pro/issues/2143)) ([306a858](https://github.com/oaslananka/kicad-mcp-pro/commit/306a8581a1b98edb27df01548c8b59c997335909))
* **setup:** recognize shipped client config names in diagnostics ([#2142](https://github.com/oaslananka/kicad-mcp-pro/issues/2142)) ([8042b0f](https://github.com/oaslananka/kicad-mcp-pro/commit/8042b0f97b31bc0a82dadafe492d4a2855a5bb43))
* **variants:** read verified saved native schematic population ([#2141](https://github.com/oaslananka/kicad-mcp-pro/issues/2141)) ([b1698b5](https://github.com/oaslananka/kicad-mcp-pro/commit/b1698b57e74e4e985b11c0f27c35b12ccbaa3ec6))

## [4.30.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.30.1...mcp-server-v4.30.2) (2026-12-14)


### Bug Fixes

* **deps:** keep Apps SDK Hono within upstream supported range ([#2137](https://github.com/oaslananka/kicad-mcp-pro/issues/2137)) ([147b608](https://github.com/oaslananka/kicad-mcp-pro/commit/147b608452693e50e5dc2ea346b6d60001d4f3b7))
* **routing:** explain safe FreeRouting runtime recovery ([#2130](https://github.com/oaslananka/kicad-mcp-pro/issues/2130)) ([7f82f3c](https://github.com/oaslananka/kicad-mcp-pro/commit/7f82f3c9c142b28498745f2852485aca94e131e5))
* **variants:** reject ambiguous native names and preserve override order ([#2135](https://github.com/oaslananka/kicad-mcp-pro/issues/2135)) ([1e650c2](https://github.com/oaslananka/kicad-mcp-pro/commit/1e650c2429813b10bde968981bd60f847b82d3cf))

## [4.30.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.30.0...mcp-server-v4.30.1) (2026-12-14)


### Bug Fixes

* **compat:** qualify KiCad 10.0.9 on supported platform surfaces ([#2127](https://github.com/oaslananka/kicad-mcp-pro/issues/2127)) ([df1f975](https://github.com/oaslananka/kicad-mcp-pro/commit/df1f97553d6a03190ab158518f3413bd3d56e366))
* **doctor:** align stable KiCad CLI reference and Windows GUI qualification ([#2126](https://github.com/oaslananka/kicad-mcp-pro/issues/2126)) ([4f5a0dd](https://github.com/oaslananka/kicad-mcp-pro/commit/4f5a0dd7e332fe78def0ab581783711540492115))

## [4.30.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.29.0...mcp-server-v4.30.0) (2026-12-13)


### Features

* **routing:** support operator-configured native FreeRouting CLI ([#2117](https://github.com/oaslananka/kicad-mcp-pro/issues/2117)) ([1316dde](https://github.com/oaslananka/kicad-mcp-pro/commit/1316dde6835385ddcbc0bed499a5b2217a317246))


### Bug Fixes

* **routing:** honor SES resolution and preserve native-saved copper ([#2112](https://github.com/oaslananka/kicad-mcp-pro/issues/2112)) ([e9ed71e](https://github.com/oaslananka/kicad-mcp-pro/commit/e9ed71e22855c90fd26d218ac5d369130f1539ac))
* **routing:** publish only fresh SES output from each invocation ([#2115](https://github.com/oaslananka/kicad-mcp-pro/issues/2115)) ([6c36f17](https://github.com/oaslananka/kicad-mcp-pro/commit/6c36f17d838c090a758a4142fbab113dfe527885))
* **routing:** report completion only from engine evidence ([#2110](https://github.com/oaslananka/kicad-mcp-pro/issues/2110)) ([90c785f](https://github.com/oaslananka/kicad-mcp-pro/commit/90c785f2d0d3309b87bc439421d56a19f906d7b0))


### Documentation

* **ipc:** distinguish historical SDK evidence from current lock ([#2118](https://github.com/oaslananka/kicad-mcp-pro/issues/2118)) ([c348e72](https://github.com/oaslananka/kicad-mcp-pro/commit/c348e72c5d50d45683277a9e0b01e339eac32f51))

## [4.29.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.28.2...mcp-server-v4.29.0) (2026-12-13)


### Features

* **variants:** opt-in native DNP variant authoring on one saved instance ([#2102](https://github.com/oaslananka/kicad-mcp-pro/issues/2102)) ([e5443fa](https://github.com/oaslananka/kicad-mcp-pro/commit/e5443fa2eae6acafb86d64fe472591281df29022))


### Bug Fixes

* **ci:** make cloud regression checks explicit ([#2106](https://github.com/oaslananka/kicad-mcp-pro/issues/2106)) ([2aa9ed2](https://github.com/oaslananka/kicad-mcp-pro/commit/2aa9ed2422375e0caa7fbfc9ce7715d95a2899b9))
* **mcp:** mark PCB inspection, project checks and route previews as read-only ([#2105](https://github.com/oaslananka/kicad-mcp-pro/issues/2105)) ([02b8bfb](https://github.com/oaslananka/kicad-mcp-pro/commit/02b8bfbc25a8a5010ceba94cc2dbeb18b64da840))
* **variants:** state that MCP overrides are not native KiCad state ([#2101](https://github.com/oaslananka/kicad-mcp-pro/issues/2101)) ([584d4b4](https://github.com/oaslananka/kicad-mcp-pro/commit/584d4b45287daf6d3179a8a7e5c5e9350397afdf))

### Security

* Security maintenance updates for the Python server. Upgrade to this release; advisory details will follow verified patched-package availability.
* **cloud:** improve device ingress and egress validation and offline acceptance coverage; no production pilot enablement is implied ([e165e7d](https://github.com/oaslananka/kicad-mcp-pro/commit/e165e7d040975bda5613aa41c73c3e2505a98de8)).


## [4.28.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.28.1...mcp-server-v4.28.2) (2026-12-09)


### Performance Improvements

* **ci:** parallelize sealed JavaScript coverage before Sonar ([#2082](https://github.com/oaslananka/kicad-mcp-pro/issues/2082)) ([a143c6f](https://github.com/oaslananka/kicad-mcp-pro/commit/a143c6fdbe50fa22c6aaf858d1718d103ce0405a))

## [4.28.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.28.0...mcp-server-v4.28.1) (2026-12-09)


### Bug Fixes
* **validation:** harden report and project state handling ([b10972d](https://github.com/oaslananka/kicad-mcp-pro/commit/b10972d9a667b1d7847a3814ae7772dabc8cfc22))

* **pcb:** preserve native hierarchical instance identity during sync ([#2083](https://github.com/oaslananka/kicad-mcp-pro/issues/2083)) ([b303b1d](https://github.com/oaslananka/kicad-mcp-pro/commit/b303b1d1007033f71c12fd6c38fa1df431cca944))

## [4.28.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.27.1...mcp-server-v4.28.0) (2026-12-08)


### Features

* **cloud:** portable Doppler-selected production deployment ([#2052](https://github.com/oaslananka/kicad-mcp-pro/issues/2052)) ([92c20a1](https://github.com/oaslananka/kicad-mcp-pro/commit/92c20a15e3679f90f8d780726bb326b8ae26df5f))
* **eval:** provide isolated external schematic MCP sessions ([#2050](https://github.com/oaslananka/kicad-mcp-pro/issues/2050)) ([d202a3e](https://github.com/oaslananka/kicad-mcp-pro/commit/d202a3e016d5cfba1fc873e2a6778c79e367bfbc))
* **eval:** qualify disposable native PCB GUI in a bounded Linux sandbox ([#2048](https://github.com/oaslananka/kicad-mcp-pro/issues/2048)) ([332a75f](https://github.com/oaslananka/kicad-mcp-pro/commit/332a75f8cb4c8552bcd42d89664f5e28a7e0efa1))
* **eval:** verify bounded native PCB write and saved-board readback ([#2049](https://github.com/oaslananka/kicad-mcp-pro/issues/2049)) ([0cfc77a](https://github.com/oaslananka/kicad-mcp-pro/commit/0cfc77a9befd837d6fdea18d6f5dc6c1a6828f90))
* **validation:** add opt-in repeated PCB verification ([#2074](https://github.com/oaslananka/kicad-mcp-pro/issues/2074)) ([f65134e](https://github.com/oaslananka/kicad-mcp-pro/commit/f65134e5b8c233f124cfa9ab15c31f741105a7f6))


### Bug Fixes

* **apps:** unify project directory validation boundary ([#2078](https://github.com/oaslananka/kicad-mcp-pro/issues/2078)) ([8f6c227](https://github.com/oaslananka/kicad-mcp-pro/commit/8f6c22717d610c5db3ea0f867f3062f9b48477b5))
* **schematic:** preserve shared connectivity when deleting symbols ([#2080](https://github.com/oaslananka/kicad-mcp-pro/issues/2080)) ([61bc18f](https://github.com/oaslananka/kicad-mcp-pro/commit/61bc18f1d5f808f440840ac4ae569c5c09b738f3))
* **apps:** enforce selected project filesystem containment ([#2076](https://github.com/oaslananka/kicad-mcp-pro/issues/2076)) ([78817ec](https://github.com/oaslananka/kicad-mcp-pro/commit/78817ec546b6522a9343a0a0a2cb33f73cec89bf))
* **ci:** automatically queue all protected dependency updates ([#2062](https://github.com/oaslananka/kicad-mcp-pro/issues/2062)) ([8ee0b9e](https://github.com/oaslananka/kicad-mcp-pro/commit/8ee0b9ed8c04ec617aea028d2b6df9767755b840))
* **ci:** cancel superseded validation without weakening gates ([#2068](https://github.com/oaslananka/kicad-mcp-pro/issues/2068)) ([059187f](https://github.com/oaslananka/kicad-mcp-pro/commit/059187fbae6bfea255007fbbc5bb7d3f3e161ac8))
* **ci:** require complete same-run coverage for Sonar and main releases ([#2064](https://github.com/oaslananka/kicad-mcp-pro/issues/2064)) ([0f237f9](https://github.com/oaslananka/kicad-mcp-pro/commit/0f237f92e5a6f9febe85230d7f2ab503fdb7dc4e))
* **cloud:** restore dark-first appearance and persistent theme choice ([#2055](https://github.com/oaslananka/kicad-mcp-pro/issues/2055)) ([e9dc068](https://github.com/oaslananka/kicad-mcp-pro/commit/e9dc068e9ab9802e49125c54e3ae0e8c55f1957e))
* **eval:** block unsupported Ops PCB benchmark preflight before IPC ([#2047](https://github.com/oaslananka/kicad-mcp-pro/issues/2047)) ([4a40cf8](https://github.com/oaslananka/kicad-mcp-pro/commit/4a40cf8dfeb3caf335e87813d975b4b6e7793d39))
* **validation:** reject incomplete PCB evidence and scope refill advice ([#2070](https://github.com/oaslananka/kicad-mcp-pro/issues/2070)) ([c9c62bc](https://github.com/oaslananka/kicad-mcp-pro/commit/c9c62bcdc118fbfbd3bc0f2e84f35a3701b48136))

## [4.27.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.27.0...mcp-server-v4.27.1) (2026-12-05)


### Bug Fixes

* **schematic:** document portable project sheet links ([#2045](https://github.com/oaslananka/kicad-mcp-pro/issues/2045)) ([6e7522a](https://github.com/oaslananka/kicad-mcp-pro/commit/6e7522a78b18a47647533693b0eb3b1a40ccc8a3))

## [4.27.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.26.2...mcp-server-v4.27.0) (2026-12-05)


### Features

* **ui:** unify PCB Slate + Cyan design system and fix UX bugs across all surfaces ([#2041](https://github.com/oaslananka/kicad-mcp-pro/issues/2041)) ([5e70267](https://github.com/oaslananka/kicad-mcp-pro/commit/5e70267cc595bd3f89fcd17f95dbecdd8e86a54b))


### Bug Fixes

* **ci:** queue standalone Docker digest updates ([#2039](https://github.com/oaslananka/kicad-mcp-pro/issues/2039)) ([#2040](https://github.com/oaslananka/kicad-mcp-pro/issues/2040)) ([704cce5](https://github.com/oaslananka/kicad-mcp-pro/commit/704cce5c910ce5fb3db6568981648cd721300a84))
* **cli:** isolate launcher startup and exercise installed wheel recovery ([#2043](https://github.com/oaslananka/kicad-mcp-pro/issues/2043)) ([62f2399](https://github.com/oaslananka/kicad-mcp-pro/commit/62f23991e9ec5a38bb56ae93c28eb4943c1beaaf))

## [4.26.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.26.1...mcp-server-v4.26.2) (2026-12-03)


### Bug Fixes

* **pcb:** avoid redundant native footprint moves ([#2031](https://github.com/oaslananka/kicad-mcp-pro/issues/2031)) ([d86ea8b](https://github.com/oaslananka/kicad-mcp-pro/commit/d86ea8b4567b9df2fe9e71d726b4d01f7635a4c4))

## [4.26.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.26.0...mcp-server-v4.26.1) (2026-12-01)


### Security

* **cloud:** update WebSocket dependency ws to 8.23.1 to address CVE-2026-140009 ([#2030](https://github.com/oaslananka/kicad-mcp-pro/pull/2030)) ([9d7f5bf](https://github.com/oaslananka/kicad-mcp-pro/commit/9d7f5bfe199e772f346a41c94407e5d1acb38be8)). This change applies to the Cloud service; deployment is separate from Python/npm package publication.

### Bug Fixes

* **validation:** reuse schematic parses and reject mixed project revisions ([#1953](https://github.com/oaslananka/kicad-mcp-pro/issues/1953)) ([b866776](https://github.com/oaslananka/kicad-mcp-pro/commit/b8667767a8ec93d887ccb48eb7c67328ad9f3cce))

* **ci:** classify repository test sources in SonarCloud ([#2017](https://github.com/oaslananka/kicad-mcp-pro/issues/2017)) ([cc14b50](https://github.com/oaslananka/kicad-mcp-pro/commit/cc14b50db21dcfb9aa1aa06f307afa16392e71fe))
* **cloud:** add accessible project review document title ([#2016](https://github.com/oaslananka/kicad-mcp-pro/issues/2016)) ([342fe8d](https://github.com/oaslananka/kicad-mcp-pro/commit/342fe8d29f8420681288be99096f394e5b5e5519))
* **cloud:** preserve local Connector ownership and recover registered sessions ([#2025](https://github.com/oaslananka/kicad-mcp-pro/issues/2025)) ([b63c122](https://github.com/oaslananka/kicad-mcp-pro/commit/b63c122cc7b06dcd726241e871fe27dc9c6eb741))
* **cloud:** preserve verified native PCB edit groups and recovery ([#2019](https://github.com/oaslananka/kicad-mcp-pro/issues/2019)) ([efc4ee9](https://github.com/oaslananka/kicad-mcp-pro/commit/efc4ee9f3c4a402dfbf380c2f5705cbf91bb5d93))
* **cloud:** simplify project access to one Off / Read / Edit choice ([#2018](https://github.com/oaslananka/kicad-mcp-pro/issues/2018)) ([cf8b5fa](https://github.com/oaslananka/kicad-mcp-pro/commit/cf8b5fa848e918a9c14422e50f4bb7a61eb4e82f))
* **deps:** patch cross-spawn in remaining lockfiles ([#2026](https://github.com/oaslananka/kicad-mcp-pro/issues/2026)) ([745577a](https://github.com/oaslananka/kicad-mcp-pro/commit/745577ab189420800ebda846096227b43a8989e3))
* **web:** remember local project as an explicit reopen choice ([#2027](https://github.com/oaslananka/kicad-mcp-pro/issues/2027)) ([a5c72e2](https://github.com/oaslananka/kicad-mcp-pro/commit/a5c72e2368080aad1905d01d0917eb407823995d))


### Documentation

* **agents:** record installed Codex readonly observations ([#2028](https://github.com/oaslananka/kicad-mcp-pro/issues/2028)) ([5f8e118](https://github.com/oaslananka/kicad-mcp-pro/commit/5f8e118fbad219851db11d6efbb1734e72bb2e57))

### Compatibility

* The Python package permits kicad-python 0.9.x (locked SDK 0.9.0). Native table/reference-point updates and footprint polygon-closure parity remain limited on KiCad 10.0.8; this release does not claim those issues are resolved.

## [4.26.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.25.0...mcp-server-v4.26.0) (2026-11-29)


### Features

* **analysis:** run bounded offline reference physics with native solver evidence ([#2007](https://github.com/oaslananka/kicad-mcp-pro/issues/2007)) ([b6468aa](https://github.com/oaslananka/kicad-mcp-pro/commit/b6468aa472821274d7df029e51e6f3e92c922d60))
* **pcb:** courtyard-guided placement with bounded native fallback ([#1999](https://github.com/oaslananka/kicad-mcp-pro/issues/1999)) ([e2944d8](https://github.com/oaslananka/kicad-mcp-pro/commit/e2944d88fe3454f8f9a0b33b68a6f09c1e996fe0))
* **pcb:** show review-only rejected placement coordinates ([#2004](https://github.com/oaslananka/kicad-mcp-pro/issues/2004)) ([17c844e](https://github.com/oaslananka/kicad-mcp-pro/commit/17c844efb6444343744d36e19771beb672838e75))
* **routing:** review explicitly selected physical pad UUIDs ([#2006](https://github.com/oaslananka/kicad-mcp-pro/issues/2006)) ([732af18](https://github.com/oaslananka/kicad-mcp-pro/commit/732af18208ca7a7ad669acb9b5dd019f59cac3f0))


### Bug Fixes

* **ci:** require complete evidence before coverage publication ([#1992](https://github.com/oaslananka/kicad-mcp-pro/issues/1992)) ([08015a2](https://github.com/oaslananka/kicad-mcp-pro/commit/08015a2915253cbc15e0356d62d60ae2cb3868b5))
* **emc:** qualify read-only live board review and discovery ([#1986](https://github.com/oaslananka/kicad-mcp-pro/issues/1986)) ([c726de3](https://github.com/oaslananka/kicad-mcp-pro/commit/c726de326549ee51fef7d3cdd6fd52e1c2da1c73))
* **emc:** report stored return-path evidence without false assurance ([#1985](https://github.com/oaslananka/kicad-mcp-pro/issues/1985)) ([28e485b](https://github.com/oaslananka/kicad-mcp-pro/commit/28e485bb7af412072d87a461845f1369995bf32b))
* **export:** honor native 3D render boolean options and diagnostics ([#1973](https://github.com/oaslananka/kicad-mcp-pro/issues/1973)) ([f2406b0](https://github.com/oaslananka/kicad-mcp-pro/commit/f2406b09778a9802ca58dd0975f8d8ba2749aa75))
* **export:** publish only fresh render artifacts ([#1988](https://github.com/oaslananka/kicad-mcp-pro/issues/1988)) ([3b601b5](https://github.com/oaslananka/kicad-mcp-pro/commit/3b601b5b577f403b4cb43ecb62d3b00308361ccb))
* **mcp:** expose typed zone corners and transaction limits ([#1977](https://github.com/oaslananka/kicad-mcp-pro/issues/1977)) ([167c877](https://github.com/oaslananka/kicad-mcp-pro/commit/167c877ef047a20d7887f8443b4657541b9ba9eb))
* **mcp:** preserve tool error classification and registration integrity ([#1971](https://github.com/oaslananka/kicad-mcp-pro/issues/1971)) ([ec23c97](https://github.com/oaslananka/kicad-mcp-pro/commit/ec23c97cfb8171a744cfe2fd67471734060ea0fc))
* **pcb:** align noncardinal footprint rotation with native rounding ([#1981](https://github.com/oaslananka/kicad-mcp-pro/issues/1981)) ([e60b337](https://github.com/oaslananka/kicad-mcp-pro/commit/e60b3372b23b53fcaa57eb81d26fc3ea93de131f))
* **pcb:** batch bounded local placement previews ([#1998](https://github.com/oaslananka/kicad-mcp-pro/issues/1998)) ([4442839](https://github.com/oaslananka/kicad-mcp-pro/commit/444283954115b667783c881f66ae9f8412294cc8))
* **pcb:** center mounting-hole keepouts without own NPTH violation ([#1976](https://github.com/oaslananka/kicad-mcp-pro/issues/1976)) ([273a9ed](https://github.com/oaslananka/kicad-mcp-pro/commit/273a9ed338c8457862e068bc20ffbf66a8d3e478))
* **pcb:** distinguish unprobed transaction support and verify IPC discovery ([#1972](https://github.com/oaslananka/kicad-mcp-pro/issues/1972)) ([d527a9f](https://github.com/oaslananka/kicad-mcp-pro/commit/d527a9f88836a72d35a5db96df1cc558fa14f785))
* **pcb:** explain native placement connectivity regressions ([#2003](https://github.com/oaslananka/kicad-mcp-pro/issues/2003)) ([f11db1e](https://github.com/oaslananka/kicad-mcp-pro/commit/f11db1ec0698ec575c2d3a9bccf4d35b3c995669))
* **pcb:** preserve footprint keepout intent across stackup changes ([#1978](https://github.com/oaslananka/kicad-mcp-pro/issues/1978)) ([12ca97b](https://github.com/oaslananka/kicad-mcp-pro/commit/12ca97bc670fde42b249aafadb276fd1b313a6f3))
* **pcb:** preserve measured decoupling intent during placement ([#2000](https://github.com/oaslananka/kicad-mcp-pro/issues/2000)) ([162d7c7](https://github.com/oaslananka/kicad-mcp-pro/commit/162d7c7f1a707c7b19282398b11284d7f413c1d2))
* **pcb:** preserve placement coordinate frames and locked footprints ([#1982](https://github.com/oaslananka/kicad-mcp-pro/issues/1982)) ([9b22dfe](https://github.com/oaslananka/kicad-mcp-pro/commit/9b22dfe261bba00eff9de8325e5f94a9e481f472))
* **pcb:** recover invalid placement with qualified courtyard projection ([#2001](https://github.com/oaslananka/kicad-mcp-pro/issues/2001)) ([ab871fc](https://github.com/oaslananka/kicad-mcp-pro/commit/ab871fc9e15b0183869b4742d6727c5b0026ccfc))
* **pcb:** reject native DRC placement regressions ([#1995](https://github.com/oaslananka/kicad-mcp-pro/issues/1995)) ([bac9bcf](https://github.com/oaslananka/kicad-mcp-pro/commit/bac9bcf2071f69c83a2600162b8df46298e198d1))
* **pcb:** search beyond invalid placement targets safely ([#2002](https://github.com/oaslananka/kicad-mcp-pro/issues/2002)) ([ba02169](https://github.com/oaslananka/kicad-mcp-pro/commit/ba0216944f297c6c722572d6d939c9d754f96343))
* **pcb:** try bounded local move after rejected placement ([#1997](https://github.com/oaslananka/kicad-mcp-pro/issues/1997)) ([69f3907](https://github.com/oaslananka/kicad-mcp-pro/commit/69f390775d5ffa5f0e6a937e7ad53d3689a6596d))
* **pcb:** verify custom DRC rules during placement ([#1996](https://github.com/oaslananka/kicad-mcp-pro/issues/1996)) ([b97eb54](https://github.com/oaslananka/kicad-mcp-pro/commit/b97eb549d4334f2a7fcdbc8427eb3404cf863c0a))
* **routing:** generate rail width constraints from reviewed saved-board evidence ([#1987](https://github.com/oaslananka/kicad-mcp-pro/issues/1987)) ([8caaa74](https://github.com/oaslananka/kicad-mcp-pro/commit/8caaa7430b7d6363668638e30a5f70bcafa8731e))
* **routing:** refuse ambiguous physical pad labels ([#2005](https://github.com/oaslananka/kicad-mcp-pro/issues/2005)) ([1fa517c](https://github.com/oaslananka/kicad-mcp-pro/commit/1fa517c955b4f6dc505ad8cc9ff392cdf8d5857b))
* **routing:** scope native differential pair rules safely ([#1984](https://github.com/oaslananka/kicad-mcp-pro/issues/1984)) ([26bd9ea](https://github.com/oaslananka/kicad-mcp-pro/commit/26bd9eaad594587cd82d8bbe59a5120295ad114d))
* **si:** distinguish pair topology evidence from delay estimates ([#1989](https://github.com/oaslananka/kicad-mcp-pro/issues/1989)) ([f9e7ceb](https://github.com/oaslananka/kicad-mcp-pro/commit/f9e7ceb3e33125603e814d8c631f9066a0baa715))
* **si:** include unrouted nets in pair identity evidence ([#1993](https://github.com/oaslananka/kicad-mcp-pro/issues/1993)) ([d4e0bb1](https://github.com/oaslananka/kicad-mcp-pro/commit/d4e0bb1792a5a33addffbf05ac67d1638902bcac))
* **simulation:** reject stale and failed ngspice results ([#1994](https://github.com/oaslananka/kicad-mcp-pro/issues/1994)) ([c24ac2c](https://github.com/oaslananka/kicad-mcp-pro/commit/c24ac2c68d211de59965134f969200f360bfd684))
* **si:** validate interface specs and emit conditional executable guidance ([#1974](https://github.com/oaslananka/kicad-mcp-pro/issues/1974)) ([065727b](https://github.com/oaslananka/kicad-mcp-pro/commit/065727ba38967ef355dd90924af42d73f06441d2))
* **validation:** distinguish signal inputs from power rail bypass requirements ([#1980](https://github.com/oaslananka/kicad-mcp-pro/issues/1980)) ([9cdc345](https://github.com/oaslananka/kicad-mcp-pro/commit/9cdc345f95ac92002f12ba40048ade31d3a2650f))
* **validation:** reject stale linked-sheet ERC evidence ([#1990](https://github.com/oaslananka/kicad-mcp-pro/issues/1990)) ([23b1e56](https://github.com/oaslananka/kicad-mcp-pro/commit/23b1e561ac757127a8e259329539c2eff942ab22))
* **validation:** resolve grouped physical pins in component contracts ([#1979](https://github.com/oaslananka/kicad-mcp-pro/issues/1979)) ([3871905](https://github.com/oaslananka/kicad-mcp-pro/commit/3871905b3aa4753165564d39ffaf54c762299a3e))


### Performance Improvements

* **validation:** reuse checked schematic analyses and reduce trace noise ([#1975](https://github.com/oaslananka/kicad-mcp-pro/issues/1975)) ([e5d6360](https://github.com/oaslananka/kicad-mcp-pro/commit/e5d6360ea94911cd3a1268561c5e864f0061ca50))

## [4.25.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.24.0...mcp-server-v4.25.0) (2026-11-27)


### Features

* **eval:** reviewed Codex reference-board execution evidence ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1913](https://github.com/oaslananka/kicad-mcp-pro/issues/1913)) ([a1bb3fa](https://github.com/oaslananka/kicad-mcp-pro/commit/a1bb3fa8675aadf48348edeaf40f69607e0b22b7))


### Bug Fixes

* harden tool execution and release boundaries ([#1970](https://github.com/oaslananka/kicad-mcp-pro/issues/1970)) ([bff270c](https://github.com/oaslananka/kicad-mcp-pro/commit/bff270c4a37aabcb541f1a9f52c8f937fbe174c4))
* **ipc:** normalize filesystem socket paths at the connection boundary ([#1962](https://github.com/oaslananka/kicad-mcp-pro/issues/1962)) ([c0c2155](https://github.com/oaslananka/kicad-mcp-pro/commit/c0c2155b9915539b0e3d6b8ab1686bfa0ae0feb9))
* **pcb:** preserve native upright text alignment during rotation ([#1967](https://github.com/oaslananka/kicad-mcp-pro/issues/1967)) ([9f7a4ed](https://github.com/oaslananka/kicad-mcp-pro/commit/9f7a4ed79fb35ac4a3e1134c648a0b6ee22d6e3c))
* **pcb:** transform footprint rule areas in board coordinates ([#1965](https://github.com/oaslananka/kicad-mcp-pro/issues/1965)) ([31e9ad9](https://github.com/oaslananka/kicad-mcp-pro/commit/31e9ad9ff040f925c75e6ef15ecadf56d6e5c05e))
* **validation:** serialize placement metrics from one analysis ([#1969](https://github.com/oaslananka/kicad-mcp-pro/issues/1969)) ([8f3627c](https://github.com/oaslananka/kicad-mcp-pro/commit/8f3627c7ece04e3c14b72e2224f62c35b1c6b6f8))


### Documentation

* **pcm:** record current IPC qualification and platform blockers ([#1959](https://github.com/oaslananka/kicad-mcp-pro/issues/1959)) ([41c6eef](https://github.com/oaslananka/kicad-mcp-pro/commit/41c6eef58e0df63d175b9f64ed797be97801b3f7))
* **pcm:** record integrated Linux install-to-sync acceptance ([#1960](https://github.com/oaslananka/kicad-mcp-pro/issues/1960)) ([8cf0aec](https://github.com/oaslananka/kicad-mcp-pro/commit/8cf0aecb5e3457029b89f0b68211cc5d9717bf2c))

## [4.24.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.23.0...mcp-server-v4.24.0) (2026-11-27)


### Features

* **release:** bind independent dispatch inputs to worker runtime ([#1936](https://github.com/oaslananka/kicad-mcp-pro/issues/1936)) ([ec55735](https://github.com/oaslananka/kicad-mcp-pro/commit/ec5573581fd7fb76063b5cff1ef37d661c311c98))
* **release:** bind signed Python request to owner and producer ([#1924](https://github.com/oaslananka/kicad-mcp-pro/issues/1924)) ([8f49d85](https://github.com/oaslananka/kicad-mcp-pro/commit/8f49d85dad5169e5cde38a78d08c1078f0e2da1e))
* **release:** fetch verified worker producer packages after preflight ([#1938](https://github.com/oaslananka/kicad-mcp-pro/issues/1938)) ([446673e](https://github.com/oaslananka/kicad-mcp-pro/commit/446673eea687f91855ed2432241096387a2678c6))
* **release:** independently verify worker producer evidence ([#1937](https://github.com/oaslananka/kicad-mcp-pro/issues/1937)) ([4e15b86](https://github.com/oaslananka/kicad-mcp-pro/commit/4e15b86c87a5e4d52a728ddcc090dbbf7f72bb9f))
* **release:** prepare read-only Python registry receipt ([#1939](https://github.com/oaslananka/kicad-mcp-pro/issues/1939)) ([0791a8d](https://github.com/oaslananka/kicad-mcp-pro/commit/0791a8dba83b14418f3539fcc7a88fd18c5f31d8))
* **release:** prepare verified post-dispatch owner bindings ([#1934](https://github.com/oaslananka/kicad-mcp-pro/issues/1934)) ([c8aafc4](https://github.com/oaslananka/kicad-mcp-pro/commit/c8aafc416b9e5b8149aa9fe6be017e391b83cffe))
* **release:** prepare verified unsigned owner manifests ([#1933](https://github.com/oaslananka/kicad-mcp-pro/issues/1933)) ([386920e](https://github.com/oaslananka/kicad-mcp-pro/commit/386920e5c79353bad332068af0e136d776d7966f))
* **release:** reconcile Python worker receipt with independent owner pin ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1942](https://github.com/oaslananka/kicad-mcp-pro/issues/1942)) ([dbb01b5](https://github.com/oaslananka/kicad-mcp-pro/commit/dbb01b55352862bf2108c91576f9b277a3d2cb46))
* **release:** rehearse isolated owner and registry worker handoff ([#1920](https://github.com/oaslananka/kicad-mcp-pro/issues/1920)) ([017d5f9](https://github.com/oaslananka/kicad-mcp-pro/commit/017d5f99d0b0c9cee214966d4f490d3fd6775463))
* **release:** rehearse isolated signed Python handoff ([#1923](https://github.com/oaslananka/kicad-mcp-pro/issues/1923)) ([f1e8a3c](https://github.com/oaslananka/kicad-mcp-pro/commit/f1e8a3c3f13665172bcf9ec6723d0338546e5256))
* **release:** rehearse signed handoff on isolated tag ([#1928](https://github.com/oaslananka/kicad-mcp-pro/issues/1928)) ([6cc882b](https://github.com/oaslananka/kicad-mcp-pro/commit/6cc882b467b36a91e6e43f4c9ce54c226fefd7d6))
* **release:** verify and fetch exact terminal Python receipt artifact ([#1941](https://github.com/oaslananka/kicad-mcp-pro/issues/1941)) ([71b0d23](https://github.com/oaslananka/kicad-mcp-pro/commit/71b0d237942c58deaec4b0d0fd448484a24236ef))
* **release:** verify exact signed Python worker request delivery ([#1925](https://github.com/oaslananka/kicad-mcp-pro/issues/1925)) ([80ca50c](https://github.com/oaslananka/kicad-mcp-pro/commit/80ca50cde9a5048db4272834fca4e19098df6dc2))
* **release:** verify live protected tag and numeric owner identity ([#1921](https://github.com/oaslananka/kicad-mcp-pro/issues/1921)) ([0a31629](https://github.com/oaslananka/kicad-mcp-pro/commit/0a31629db6ccaee425d73274cfcf73abba6a3ae8))
* **release:** verify signed Python worker handoff manifest ([#1922](https://github.com/oaslananka/kicad-mcp-pro/issues/1922)) ([4da905a](https://github.com/oaslananka/kicad-mcp-pro/commit/4da905ae9a5720ac8d65f14e99d446bea8e317de))
* **release:** verify signed terminal Python registry receipt as owner ([#1940](https://github.com/oaslananka/kicad-mcp-pro/issues/1940)) ([1566957](https://github.com/oaslananka/kicad-mcp-pro/commit/1566957dab42ac07da3bcc2c2de7c2709ea16ae0))
* **release:** verify signed worker requests before package download ([#1935](https://github.com/oaslananka/kicad-mcp-pro/issues/1935)) ([9ec10c4](https://github.com/oaslananka/kicad-mcp-pro/commit/9ec10c4c4ad8911dcfd1b1f9ce3e9bc703e80456))


### Bug Fixes

* **cloud:** single-command device recovery without implicit projects ([#1944](https://github.com/oaslananka/kicad-mcp-pro/issues/1944)) ([#1945](https://github.com/oaslananka/kicad-mcp-pro/issues/1945)) ([71e03fb](https://github.com/oaslananka/kicad-mcp-pro/commit/71e03fb10661e24ac938dad8c38c8aedfe14297b))
* **docs:** describe current IPC companion and qualify PCM evidence ([#1918](https://github.com/oaslananka/kicad-mcp-pro/issues/1918)) ([aaecbfa](https://github.com/oaslananka/kicad-mcp-pro/commit/aaecbfaf7626582f722abc14546e00ca5a94982a))
* **release:** await exact owner job transitions ([#1931](https://github.com/oaslananka/kicad-mcp-pro/issues/1931)) ([cb93dd8](https://github.com/oaslananka/kicad-mcp-pro/commit/cb93dd8e15624325bf68839b6ee7e2f6e93f6908))
* **release:** bound tagged owner discovery wait ([#1929](https://github.com/oaslananka/kicad-mcp-pro/issues/1929)) ([54e46e4](https://github.com/oaslananka/kicad-mcp-pro/commit/54e46e4a8ec500e65d944d0986a2965bfc15597f))
* **release:** handle production worker owner transitions ([#1932](https://github.com/oaslananka/kicad-mcp-pro/issues/1932)) ([fa2fa78](https://github.com/oaslananka/kicad-mcp-pro/commit/fa2fa7831ea11beafd01d9455415e4dc4681cb9c))
* **release:** recover interrupted Python package uploads ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1919](https://github.com/oaslananka/kicad-mcp-pro/issues/1919)) ([fb192a7](https://github.com/oaslananka/kicad-mcp-pro/commit/fb192a79b54186ebf8724889e698373bc8c145a0))
* **release:** use exact tagged owner selector ([#1930](https://github.com/oaslananka/kicad-mcp-pro/issues/1930)) ([32ccfb8](https://github.com/oaslananka/kicad-mcp-pro/commit/32ccfb8dd6c40f0d8854b752a1553d5fc2a94380))

## [4.23.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.6...mcp-server-v4.23.0) (2026-11-25)


### Features

* **ir:** ingest verified native schematic hierarchies ([#1907](https://github.com/oaslananka/kicad-mcp-pro/issues/1907)) ([8cf3067](https://github.com/oaslananka/kicad-mcp-pro/commit/8cf3067c85b659bbf2bb381d68d3ea7c445680ae))
* **pcb:** integrate verified persistent physical footprint state ([#1912](https://github.com/oaslananka/kicad-mcp-pro/issues/1912)) ([cb905fa](https://github.com/oaslananka/kicad-mcp-pro/commit/cb905fa6373f0b23eb171fb73a472bf68c4cc009))


### Bug Fixes

* **release:** preserve published assets on recovery ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1914](https://github.com/oaslananka/kicad-mcp-pro/issues/1914)) ([c6d3d4d](https://github.com/oaslananka/kicad-mcp-pro/commit/c6d3d4d71f2d490702f75753e014f21b8168f4a8))
* **release:** require published release for Python production ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1916](https://github.com/oaslananka/kicad-mcp-pro/issues/1916)) ([78cda19](https://github.com/oaslananka/kicad-mcp-pro/commit/78cda19ef76e249e486c8cf60bc78fd69552db36))
* **state:** scope native edit tokens to live state instances ([#1908](https://github.com/oaslananka/kicad-mcp-pro/issues/1908)) ([603e194](https://github.com/oaslananka/kicad-mcp-pro/commit/603e194846b7b8249453ed150f2296401bcdea98))
* **state:** verify native sources at sidecar publication and reopen ([#1910](https://github.com/oaslananka/kicad-mcp-pro/issues/1910)) ([8a50c93](https://github.com/oaslananka/kicad-mcp-pro/commit/8a50c938a4011b45036ba249afef492c9e18a243))


### Performance Improvements

* **pcb:** reuse verified file-backed footprint listing records ([#1911](https://github.com/oaslananka/kicad-mcp-pro/issues/1911)) ([a4ec723](https://github.com/oaslananka/kicad-mcp-pro/commit/a4ec72305c11b87daf3d533ee98a5683648d439e))
* **state:** verify native sidecars without duplicate graph construction ([#1909](https://github.com/oaslananka/kicad-mcp-pro/issues/1909)) ([8c4e1a0](https://github.com/oaslananka/kicad-mcp-pro/commit/8c4e1a0ea502e1337773242ed29a556ba8d38374))

## [4.22.6](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.5...mcp-server-v4.22.6) (2026-11-24)


### Bug Fixes

* **setup:** honor HTTP endpoint and legacy console encoding ([#1905](https://github.com/oaslananka/kicad-mcp-pro/issues/1905)) ([0125841](https://github.com/oaslananka/kicad-mcp-pro/commit/01258415696cf28f960a0dda43dc1b4238f6f46b))

## [4.22.5](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.4...mcp-server-v4.22.5) (2026-11-24)


### Bug Fixes

* **cloud:** clarify saved project edit permission ([#1902](https://github.com/oaslananka/kicad-mcp-pro/issues/1902)) ([138d0d0](https://github.com/oaslananka/kicad-mcp-pro/commit/138d0d04eb15f6f00374aaa9962b058bf3a7c35c))
* **cloud:** secure signed write responses and native POSIX revisions ([#1890](https://github.com/oaslananka/kicad-mcp-pro/issues/1890)) ([6c25c06](https://github.com/oaslananka/kicad-mcp-pro/commit/6c25c066b02551d10143c0560c7beeb985a6ae9d))
* **dashboard:** distinguish empty folders from ready projects ([#1903](https://github.com/oaslananka/kicad-mcp-pro/issues/1903)) ([fbca3d0](https://github.com/oaslananka/kicad-mcp-pro/commit/fbca3d022086d32136df995ff13e24b28708c55d))

## [4.22.4](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.3...mcp-server-v4.22.4) (2026-11-24)


### Bug Fixes

* **ci:** fail promptly when Windows coverage upload is impossible ([#1896](https://github.com/oaslananka/kicad-mcp-pro/issues/1896)) ([464ce75](https://github.com/oaslananka/kicad-mcp-pro/commit/464ce756ed27afdd766e987e6dc8220cb9a8dd00))
* **ci:** retry transient exact-run coverage downloads ([#1899](https://github.com/oaslananka/kicad-mcp-pro/issues/1899)) ([5da2d78](https://github.com/oaslananka/kicad-mcp-pro/commit/5da2d780842c5ffbe65d26bbc003b8db1c2016d8))
* **schematic:** review generic connector values before completion ([#1900](https://github.com/oaslananka/kicad-mcp-pro/issues/1900)) ([3548a30](https://github.com/oaslananka/kicad-mcp-pro/commit/3548a30c47e572b18a34ec007a393ea300c3c89d))

## [4.22.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.2...mcp-server-v4.22.3) (2026-11-24)


### Bug Fixes

* **schematic:** repair field placement with native geometry and anchors ([#1894](https://github.com/oaslananka/kicad-mcp-pro/issues/1894)) ([26744e3](https://github.com/oaslananka/kicad-mcp-pro/commit/26744e3e6c2c22ceb239f45c3464b8a1526fe3cb))

## [4.22.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.1...mcp-server-v4.22.2) (2026-11-24)


### Bug Fixes

* **schematic:** make PNG rendering work in standard installations ([#1892](https://github.com/oaslananka/kicad-mcp-pro/issues/1892)) ([a34fc8e](https://github.com/oaslananka/kicad-mcp-pro/commit/a34fc8e0826926c78575b2c40577ea763e1139c6))

## [4.22.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.22.0...mcp-server-v4.22.1) (2026-11-24)


### Bug Fixes

* **cloud:** restart verified idle Windows Connector tasks ([#1891](https://github.com/oaslananka/kicad-mcp-pro/issues/1891)) ([08e2f20](https://github.com/oaslananka/kicad-mcp-pro/commit/08e2f20217dfeb3538ab268980aa0eea678dc9a9))
* **cloud:** truthful owner connection and cross-platform recovery UX ([705d328](https://github.com/oaslananka/kicad-mcp-pro/commit/705d328d534fb411846ebb400107ed7ebdb0daa2))
* **schematic:** detect own-symbol field intrusions in visual QA ([#1884](https://github.com/oaslananka/kicad-mcp-pro/issues/1884)) ([9550980](https://github.com/oaslananka/kicad-mcp-pro/commit/9550980418ff824b8ac99340f929db64ffd4997c))

## [4.22.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.6...mcp-server-v4.22.0) (2026-11-22)


### Features

* **cloud:** unify POSIX foreground and owner-approved recovery ([#1875](https://github.com/oaslananka/kicad-mcp-pro/issues/1875)) ([66faddd](https://github.com/oaslananka/kicad-mcp-pro/commit/66fadddb5d62fd7534eff71e091cec6892fbb96e))
* **schematic:** default to readable wired functional blocks ([#1873](https://github.com/oaslananka/kicad-mcp-pro/issues/1873)) ([2a63dec](https://github.com/oaslananka/kicad-mcp-pro/commit/2a63decb5d817b821bcf7b17ee5156d2026c0d1d))


### Bug Fixes

* **cloud:** wait for final database startup during restore rehearsal ([#1880](https://github.com/oaslananka/kicad-mcp-pro/issues/1880)) ([313198a](https://github.com/oaslananka/kicad-mcp-pro/commit/313198a9912050c34af813bcb108dc95e4faab29))
* **release:** reproduce MCPB archive digests across release runs ([#1878](https://github.com/oaslananka/kicad-mcp-pro/issues/1878)) ([12ba48f](https://github.com/oaslananka/kicad-mcp-pro/commit/12ba48fe155dc8a2406b403d9e77e79639e9706c))
* **schematic:** guide wired MCU blocks and enforce visual QA ([#1881](https://github.com/oaslananka/kicad-mcp-pro/issues/1881)) ([36897b4](https://github.com/oaslananka/kicad-mcp-pro/commit/36897b423b6a7009f7348a0267a36da63acf7377))
* **security:** confine Git checkpoints to authorized workspace ([#1882](https://github.com/oaslananka/kicad-mcp-pro/issues/1882)) ([efb123d](https://github.com/oaslananka/kicad-mcp-pro/commit/efb123dc96f8e496d0c5498751e3d2c4db058e4e))

## [4.21.6](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.5...mcp-server-v4.21.6) (2026-11-22)


### Bug Fixes

* **cloud:** honor POSIX connect options ([#1872](https://github.com/oaslananka/kicad-mcp-pro/issues/1872)) ([690b4ad](https://github.com/oaslananka/kicad-mcp-pro/commit/690b4ad193bb57b5040d625c1e11f0c0fb46f876))
* **release:** allow independent preflight release families ([#1876](https://github.com/oaslananka/kicad-mcp-pro/issues/1876)) ([5c4489c](https://github.com/oaslananka/kicad-mcp-pro/commit/5c4489c01e747c3075ddbaee96c7789066595346))
* **schematic:** preserve rotated label geometry and justification ([#1874](https://github.com/oaslananka/kicad-mcp-pro/issues/1874)) ([1a65ce8](https://github.com/oaslananka/kicad-mcp-pro/commit/1a65ce880024064c81e3f21e99f6c3a45cca430a))

## [4.21.5](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.4...mcp-server-v4.21.5) (2026-11-21)


### Bug Fixes

* **cloud:** preserve existing POSIX registration during recovery ([#1869](https://github.com/oaslananka/kicad-mcp-pro/issues/1869)) ([d1a8ae1](https://github.com/oaslananka/kicad-mcp-pro/commit/d1a8ae1438791625d901baab81a984f649b845cf)), closes [#1868](https://github.com/oaslananka/kicad-mcp-pro/issues/1868)
* **cloud:** tolerate cold MCP catalog startup ([#1866](https://github.com/oaslananka/kicad-mcp-pro/issues/1866)) ([#1867](https://github.com/oaslananka/kicad-mcp-pro/issues/1867)) ([408048b](https://github.com/oaslananka/kicad-mcp-pro/commit/408048b608ee5605d79378101352b9ae41811025))

## [4.21.4](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.3...mcp-server-v4.21.4) (2026-11-21)


### Bug Fixes

* **chatgpt:** scope project review to safe editor status ([#1859](https://github.com/oaslananka/kicad-mcp-pro/issues/1859)) ([de870d3](https://github.com/oaslananka/kicad-mcp-pro/commit/de870d30e0c531485a49260005f97080effe3f9e))
* **ci:** use same-run artifact backend for Windows coverage ([#1852](https://github.com/oaslananka/kicad-mcp-pro/issues/1852)) ([52a7996](https://github.com/oaslananka/kicad-mcp-pro/commit/52a79966158cdfcd57162c570b8444c5df15e639))
* **cloud:** allow bounded native IPC latency in READ queue ([#1854](https://github.com/oaslananka/kicad-mcp-pro/issues/1854)) ([bad7ae3](https://github.com/oaslananka/kicad-mcp-pro/commit/bad7ae3a67d71c93da496316137b6739fc1b9048))
* **cloud:** distinguish transient readonly timeout from policy denial ([#1861](https://github.com/oaslananka/kicad-mcp-pro/issues/1861)) ([ab420a8](https://github.com/oaslananka/kicad-mcp-pro/commit/ab420a8ebbf06186eb74106616d0956b733d1e37))
* **cloud:** distinguish unavailable catalog from missing local tool ([#1849](https://github.com/oaslananka/kicad-mcp-pro/issues/1849)) ([edc2ddc](https://github.com/oaslananka/kicad-mcp-pro/commit/edc2ddc6c8a643ce7494b35e5d9c676e8b89b8ea))
* **cloud:** keep one-command Windows startup read-only by default ([#1863](https://github.com/oaslananka/kicad-mcp-pro/issues/1863)) ([04edad8](https://github.com/oaslananka/kicad-mcp-pro/commit/04edad8e7ee93a4b74439068a7cce2c6e8951411))
* **cloud:** preserve bundled MCP App JavaScript during HTML insertion ([#1848](https://github.com/oaslananka/kicad-mcp-pro/issues/1848)) ([950d39c](https://github.com/oaslananka/kicad-mcp-pro/commit/950d39c0a81bdb7b4b815cc2d6880a7e15aa6878))
* **cloud:** retry readonly catalog after signed session refresh ([#1857](https://github.com/oaslananka/kicad-mcp-pro/issues/1857)) ([7ba215b](https://github.com/oaslananka/kicad-mcp-pro/commit/7ba215b7d7c543268b7767611a4f3be0e91d9e27))
* **cloud:** serialize bounded readonly MCP tool journeys ([#1850](https://github.com/oaslananka/kicad-mcp-pro/issues/1850)) ([f263d3b](https://github.com/oaslananka/kicad-mcp-pro/commit/f263d3b80cc0b2039199a5f3ac4d47f283f3ff64))

## [4.21.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.2...mcp-server-v4.21.3) (2026-11-20)


### Bug Fixes

* **security:** isolate untrusted project settings and KiCad executables ([d79e8a2](https://github.com/oaslananka/kicad-mcp-pro/commit/d79e8a2dab14e2e6c71558b759b214cac2c09674))

## [4.21.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.1...mcp-server-v4.21.2) (2026-11-20)


### Bug Fixes

* **ci:** resolve SonarCloud coverage path ambiguity ([616e7c0](https://github.com/oaslananka/kicad-mcp-pro/commit/616e7c0ff813a6640815982fb28bdbea92b2f981))
* **cloud:** make Windows onboarding install, upgrade and repair safely ([a3a7f10](https://github.com/oaslananka/kicad-mcp-pro/commit/a3a7f1020609bb162fccdc2dc9e71f5bd6b87adb))
* **cloud:** recover Windows pairing and one-command device restart ([4462a46](https://github.com/oaslananka/kicad-mcp-pro/commit/4462a461a5a3af31acc733b2c862ac646220fafc))

## [4.21.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.21.0...mcp-server-v4.21.1) (2026-11-20)


### Bug Fixes

* **pcb:** reject degrading force-directed placement candidates ([#1836](https://github.com/oaslananka/kicad-mcp-pro/issues/1836)) ([bf7a554](https://github.com/oaslananka/kicad-mcp-pro/commit/bf7a554643ba7419e824db27fa0475e9c00c6c85))
* **quality:** require explicit power-tree ordering ([#1838](https://github.com/oaslananka/kicad-mcp-pro/issues/1838)) ([2f2871e](https://github.com/oaslananka/kicad-mcp-pro/commit/2f2871e9b7c2a9b25b9e66f9db38b918196ec48d))
* **schematic:** keep multi-unit auto-layout positions distinct ([#1833](https://github.com/oaslananka/kicad-mcp-pro/issues/1833)) ([4dd7d34](https://github.com/oaslananka/kicad-mcp-pro/commit/4dd7d34555acf682a5b959907c93cf4f8ec7c8cb))
* **schematic:** preserve inherited footprint when child field is blank ([#1840](https://github.com/oaslananka/kicad-mcp-pro/issues/1840)) ([6fb3d8e](https://github.com/oaslananka/kicad-mcp-pro/commit/6fb3d8e9d5cce8fd978261301e8b41f6f4978d4d))

## [4.21.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.5...mcp-server-v4.21.0) (2026-11-20)


### Features

* **cloud:** one-command Windows onboarding and scoped MCP gateway ([#1830](https://github.com/oaslananka/kicad-mcp-pro/issues/1830)) ([ee83e20](https://github.com/oaslananka/kicad-mcp-pro/commit/ee83e201d7a2cca1d77f1f36d1bea832919d11bb))


### Bug Fixes

* **ci:** preserve Sonar coverage provenance on failed-job retries ([#1824](https://github.com/oaslananka/kicad-mcp-pro/issues/1824)) ([10dc0e3](https://github.com/oaslananka/kicad-mcp-pro/commit/10dc0e3f3283a26fbdb221540ae0d885460d6cff))
* **cloud:** clarify Connector readiness and protect Windows editing sessions ([#1823](https://github.com/oaslananka/kicad-mcp-pro/issues/1823)) ([14a7a31](https://github.com/oaslananka/kicad-mcp-pro/commit/14a7a31cfe77381c522204dc978307bd39498d08))
* **cloud:** distinguish legacy presence from connected MCP reads ([#1826](https://github.com/oaslananka/kicad-mcp-pro/issues/1826)) ([c1f89e2](https://github.com/oaslananka/kicad-mcp-pro/commit/c1f89e2b9f89d987ee8d6e9dc93e6f14664a94e8))
* **cloud:** restore owner Connector after foreground sessions ([#1825](https://github.com/oaslananka/kicad-mcp-pro/issues/1825)) ([3b00216](https://github.com/oaslananka/kicad-mcp-pro/commit/3b0021653b00ffbe055e9af990d42f0082b7fafd))
* resolve lewisfab schematic, PCB and routing issues ([#1821](https://github.com/oaslananka/kicad-mcp-pro/issues/1821)) ([ce26dc8](https://github.com/oaslananka/kicad-mcp-pro/commit/ce26dc8979299c6e25c03ae0ffe937e423672d28))
* **schematic:** edit child-sheet symbols across the project hierarchy ([#1822](https://github.com/oaslananka/kicad-mcp-pro/issues/1822)) ([22615a5](https://github.com/oaslananka/kicad-mcp-pro/commit/22615a55129e983ffb31c3c0ed11749e0f7698fe)), closes [#1783](https://github.com/oaslananka/kicad-mcp-pro/issues/1783)

## [4.20.5](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.4...mcp-server-v4.20.5) (2026-11-19)


### Bug Fixes

* **cloud:** render Connector logs safely on legacy Windows consoles ([#1819](https://github.com/oaslananka/kicad-mcp-pro/issues/1819)) ([715c496](https://github.com/oaslananka/kicad-mcp-pro/commit/715c49649e1aadd797ed65f31376b020147b67d4))

## [4.20.4](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.3...mcp-server-v4.20.4) (2026-11-19)


### Bug Fixes

* **cloud:** bound long native DRC/ERC reads before signed session expiry ([#1817](https://github.com/oaslananka/kicad-mcp-pro/issues/1817)) ([00f020c](https://github.com/oaslananka/kicad-mcp-pro/commit/00f020c84dd71d5ce8afd8df84847fb6c09f5fa7))
* **cloud:** clarify policy 1008 recovery without unnecessary re-pairing ([#1816](https://github.com/oaslananka/kicad-mcp-pro/issues/1816)) ([3b4f846](https://github.com/oaslananka/kicad-mcp-pro/commit/3b4f846d5d54aa93e4d0ef2bac67cc2c26ca9837))


### Documentation

* explain pcb_layout profile, project binding, and live PCB transactions ([#1815](https://github.com/oaslananka/kicad-mcp-pro/issues/1815)) ([24ff786](https://github.com/oaslananka/kicad-mcp-pro/commit/24ff786ff0da45155032609304586b2525f70443))

## [4.20.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.2...mcp-server-v4.20.3) (2026-11-18)


### Bug Fixes

* **cloud:** preserve long-running read-only DRC/ERC across SDK timeout ([#1811](https://github.com/oaslananka/kicad-mcp-pro/issues/1811)) ([df1efd4](https://github.com/oaslananka/kicad-mcp-pro/commit/df1efd4ecbbb2e5a5d95f673b85b7da2ee557d2f))

## [4.20.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.1...mcp-server-v4.20.2) (2026-11-18)


### Bug Fixes

* **cloud:** return complete DRC findings without disconnecting Connector ([#1805](https://github.com/oaslananka/kicad-mcp-pro/issues/1805)) ([#1807](https://github.com/oaslananka/kicad-mcp-pro/issues/1807)) ([1b8ff90](https://github.com/oaslananka/kicad-mcp-pro/commit/1b8ff90f5cc342a48904cae8b0648eb59ddc723e))

## [4.20.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.20.0...mcp-server-v4.20.1) (2026-11-18)


### Bug Fixes

* **cloud:** preserve long MCP reads without relaxing write deadlines ([#1801](https://github.com/oaslananka/kicad-mcp-pro/issues/1801)) ([#1803](https://github.com/oaslananka/kicad-mcp-pro/issues/1803)) ([ae2761a](https://github.com/oaslananka/kicad-mcp-pro/commit/ae2761a12fd06e43276e0db8ad68b124ce09f2e6))
* **drc:** generate KiCad-native custom rules with valid units ([#1770](https://github.com/oaslananka/kicad-mcp-pro/issues/1770)) ([#1799](https://github.com/oaslananka/kicad-mcp-pro/issues/1799)) ([90a62b5](https://github.com/oaslananka/kicad-mcp-pro/commit/90a62b5de96d9bb5b6a14c744fe75fc3026c5579))
* **security:** constrain variant export artifact paths ([#1806](https://github.com/oaslananka/kicad-mcp-pro/issues/1806)) ([1ddb8ce](https://github.com/oaslananka/kicad-mcp-pro/commit/1ddb8ce1d3a8a67d4670f947a582d07c9ba29130))

## [4.20.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.19.0...mcp-server-v4.20.0) (2026-11-18)


### Features

* **cloud:** audit MCP tool catalog evolution before publication ([#1791](https://github.com/oaslananka/kicad-mcp-pro/issues/1791)) ([d64e834](https://github.com/oaslananka/kicad-mcp-pro/commit/d64e834cb1190d02f7e630240daf37869d7add72))
* **cloud:** expose generated independent MCP tools in opt-in pilot ([#1792](https://github.com/oaslananka/kicad-mcp-pro/issues/1792)) ([3750c19](https://github.com/oaslananka/kicad-mcp-pro/commit/3750c193a948e199d0996db1d4c6fce418ca699b))


### Bug Fixes

* **cli:** preserve MCP JSON schema and annotation aliases ([#1797](https://github.com/oaslananka/kicad-mcp-pro/issues/1797)) ([4c6a565](https://github.com/oaslananka/kicad-mcp-pro/commit/4c6a5659dc9b99e6d620da1525ba6b12daa85a23))
* **cloud:** accept valid project stems with digits ([#1798](https://github.com/oaslananka/kicad-mcp-pro/issues/1798)) ([79a0de7](https://github.com/oaslananka/kicad-mcp-pro/commit/79a0de7687f9d878e152c63addfab54a62d48128))
* **cloud:** tolerate clock skew in signed Connector challenges ([#1790](https://github.com/oaslananka/kicad-mcp-pro/issues/1790)) ([09c6599](https://github.com/oaslananka/kicad-mcp-pro/commit/09c6599e103b1a9f36a35a8c9192b29eb57e2cb5))
* **pcb:** flip footprints with native KiCad IPC ([#1795](https://github.com/oaslananka/kicad-mcp-pro/issues/1795)) ([d2bd057](https://github.com/oaslananka/kicad-mcp-pro/commit/d2bd057261f57f0519724dd2434495264792a816))
* **pcb:** guard file-based writes against open board state ([#1793](https://github.com/oaslananka/kicad-mcp-pro/issues/1793)) ([2819f81](https://github.com/oaslananka/kicad-mcp-pro/commit/2819f81341c78b06a7eade217bf7f246297c3032))

## [4.19.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.18.0...mcp-server-v4.19.0) (2026-11-17)


### Features

* **cloud:** proxy existing local MCP tools over signed device bridge ([#1767](https://github.com/oaslananka/kicad-mcp-pro/issues/1767)) ([89716e6](https://github.com/oaslananka/kicad-mcp-pro/commit/89716e644049a8c6b73a12e2a97a5bfe07e15cd6))


### Bug Fixes

* **cloud:** honor per-client edit grants before native writes ([#1766](https://github.com/oaslananka/kicad-mcp-pro/issues/1766)) ([8c12823](https://github.com/oaslananka/kicad-mcp-pro/commit/8c12823a5d407baad78652ba6975eba8153f4355))

## [4.18.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.17.0...mcp-server-v4.18.0) (2026-11-17)


### Features

* **cloud:** enable owner-authorized native PCB writes ([#1728](https://github.com/oaslananka/kicad-mcp-pro/issues/1728)) ([2564d3a](https://github.com/oaslananka/kicad-mcp-pro/commit/2564d3a2314b2673e94b7a6880a4b8b23e0493f4))
* **cloud:** simplify project edit permission and owner reconnect ([#1765](https://github.com/oaslananka/kicad-mcp-pro/issues/1765)) ([9590804](https://github.com/oaslananka/kicad-mcp-pro/commit/9590804e7cf877c2487657f08634853beb6502a4))

## [4.17.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.16.0...mcp-server-v4.17.0) (2026-11-17)


### Features

* **research:** verify isolated read-only MCP Apps review ([#1220](https://github.com/oaslananka/kicad-mcp-pro/issues/1220)) ([#1741](https://github.com/oaslananka/kicad-mcp-pro/issues/1741)) ([d699044](https://github.com/oaslananka/kicad-mcp-pro/commit/d699044e1d3fcbdcfdf589f4d1c2caa248edcf85))
* **routing:** DRC-gated pad, USB pair and one-via routing ([#1394](https://github.com/oaslananka/kicad-mcp-pro/issues/1394)) ([#1734](https://github.com/oaslananka/kicad-mcp-pro/issues/1734)) ([87b0560](https://github.com/oaslananka/kicad-mcp-pro/commit/87b0560f01db7e1d019195fec0325b97c17c0db2))


### Bug Fixes

* **cloud:** rotate signed sessions before lease expiry ([#1727](https://github.com/oaslananka/kicad-mcp-pro/issues/1727)) ([799c9cc](https://github.com/oaslananka/kicad-mcp-pro/commit/799c9cc720222a12d88712c1feff326f32d31848))
* **deps:** update MCP client SDK to patched v2.4.0 ([#1753](https://github.com/oaslananka/kicad-mcp-pro/issues/1753)) ([68c94ac](https://github.com/oaslananka/kicad-mcp-pro/commit/68c94acb202d60d0fe118a84e02051a6babbefc1))
* **deps:** validate fast-uri v4 in ChatGPT app ([#1754](https://github.com/oaslananka/kicad-mcp-pro/issues/1754)) ([447a5ea](https://github.com/oaslananka/kicad-mcp-pro/commit/447a5ea941759df338ea48c1ed9ce892c9b07cca))
* **mcp:** cross-platform MCP compatibility and integration readiness ([#1759](https://github.com/oaslananka/kicad-mcp-pro/issues/1759)) ([d58b47c](https://github.com/oaslananka/kicad-mcp-pro/commit/d58b47c4ff41538708bc3aeb4d2c2be5079447ba))
* **mcp:** mark schematic inspection tools read-only for agent hosts ([#1761](https://github.com/oaslananka/kicad-mcp-pro/issues/1761)) ([eccc61d](https://github.com/oaslananka/kicad-mcp-pro/commit/eccc61d90a0058d036f791d2d00f9d934a4ba7da))
* **security:** resolve CSRF, bridge pairing reuse, and SPICE smuggling ([#1756](https://github.com/oaslananka/kicad-mcp-pro/issues/1756)) ([d46653a](https://github.com/oaslananka/kicad-mcp-pro/commit/d46653af00df27f0d6b5060394a08a7673b1ce9f))
* **ui:** improve accessibility, log buffer and encoding ([#1760](https://github.com/oaslananka/kicad-mcp-pro/issues/1760)) ([b9979b6](https://github.com/oaslananka/kicad-mcp-pro/commit/b9979b61ad5c9a8f22a6033296459862e98f7243))
* **validation:** keep cosmetic route corners advisory in release bundle ([#1755](https://github.com/oaslananka/kicad-mcp-pro/issues/1755)) ([7c4a48d](https://github.com/oaslananka/kicad-mcp-pro/commit/7c4a48d65bad5dff3a823d6a3d534ab9538ec195))


### Documentation

* **license:** announce AGPL-3.0-only for new project-authored distributions; preserve historical MIT grants ([d6179e5](https://github.com/oaslananka/kicad-mcp-pro/commit/d6179e55510c8cc8758b862905fd00ebaafbd2c6))
* **license:** link repository-root notices from MkDocs ([#1731](https://github.com/oaslananka/kicad-mcp-pro/issues/1731)) ([fd4c8c0](https://github.com/oaslananka/kicad-mcp-pro/commit/fd4c8c0e869243b4381bd01538b2d51966eeee92))
* plan Node.js 26 LTS migration ([#1643](https://github.com/oaslananka/kicad-mcp-pro/issues/1643)) ([6c9e9c1](https://github.com/oaslananka/kicad-mcp-pro/commit/6c9e9c178680015fd7b0ac766efaabcdaa236592))
* publish Pages with Actions and simplify documentation home ([#1733](https://github.com/oaslananka/kicad-mcp-pro/issues/1733)) ([6b63683](https://github.com/oaslananka/kicad-mcp-pro/commit/6b636839ccb423f4bf2ab00d243cf3c305183bd8))

## [4.16.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.15.1...mcp-server-v4.16.0) (2026-11-14)


### Features

* **cloud:** native project picker, foreground connector and account activity ([#1725](https://github.com/oaslananka/kicad-mcp-pro/issues/1725)) ([243e152](https://github.com/oaslananka/kicad-mcp-pro/commit/243e1524b78114517e59d87275b04bfec30b00f4))


### Bug Fixes

* **cloud:** refine device-first workspace and project cards ([#1723](https://github.com/oaslananka/kicad-mcp-pro/issues/1723)) ([9057586](https://github.com/oaslananka/kicad-mcp-pro/commit/90575868e790c16a22f0c29507c26c657f340e19))

## [4.15.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.15.0...mcp-server-v4.15.1) (2026-11-14)


### Bug Fixes

* **cloud:** clarify private remote project paths on devices page ([#1717](https://github.com/oaslananka/kicad-mcp-pro/issues/1717)) ([a839226](https://github.com/oaslananka/kicad-mcp-pro/commit/a8392263ea649fc55cc0ed800fd73c63463d48fc))
* **project:** validate project creation paths before file writes ([#1720](https://github.com/oaslananka/kicad-mcp-pro/issues/1720)) ([e9fbf98](https://github.com/oaslananka/kicad-mcp-pro/commit/e9fbf9834a484aff323c3a9407e0e8b017d2a79f))
* **security:** patch dependency alerts and harden generated-file upgrades ([#1719](https://github.com/oaslananka/kicad-mcp-pro/issues/1719)) ([006faca](https://github.com/oaslananka/kicad-mcp-pro/commit/006facac7b40a6790d2723f80e5bc45b9c7a7a6b))

## [4.15.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.14.0...mcp-server-v4.15.0) (2026-11-14)


### Features

* **cloud:** device-first projects, CLI management, usage and native DRC ([#1713](https://github.com/oaslananka/kicad-mcp-pro/issues/1713)) ([f981158](https://github.com/oaslananka/kicad-mcp-pro/commit/f981158c1ed3796169b578f99503a1f323c3275d))
* **cloud:** Simplify project workspace and AI setup ([#1715](https://github.com/oaslananka/kicad-mcp-pro/issues/1715)) ([86acfb0](https://github.com/oaslananka/kicad-mcp-pro/commit/86acfb0bbdd1374280f1425748505652715108a5))


### Bug Fixes

* **cloud:** recover expired owner forms without changing grants ([#1711](https://github.com/oaslananka/kicad-mcp-pro/issues/1711)) ([cc6144c](https://github.com/oaslananka/kicad-mcp-pro/commit/cc6144cffc8475e135c0f1bf2336ddbe7adf94d0))
* **pcb:** write stackups KiCad keeps and sync the layer table ([#1716](https://github.com/oaslananka/kicad-mcp-pro/issues/1716)) ([24c735d](https://github.com/oaslananka/kicad-mcp-pro/commit/24c735d32180dcfa79307eeee783b2a178c179f0))


### Documentation

* include Patreon in sponsor menu ([#1712](https://github.com/oaslananka/kicad-mcp-pro/issues/1712)) ([ec1f3b1](https://github.com/oaslananka/kicad-mcp-pro/commit/ec1f3b19aba9a8a764f607666ad5d46bec787b8e))

## [4.14.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.13.0...mcp-server-v4.14.0) (2026-11-12)


### Features

* **cloud:** unify graphite workspace and modernize portable MCP App ([#1707](https://github.com/oaslananka/kicad-mcp-pro/issues/1707)) ([3307b1c](https://github.com/oaslananka/kicad-mcp-pro/commit/3307b1cdfe3892cc440286d9a96792cff6969ad0))


### Bug Fixes

* **cloud:** compact accessible mobile workspace ([#1709](https://github.com/oaslananka/kicad-mcp-pro/issues/1709)) ([c7cf3ee](https://github.com/oaslananka/kicad-mcp-pro/commit/c7cf3eede6f83639218660ed3e67ca82cff82a72))
* **cloud:** run isolated native PCB DRC safely on Windows ([#1706](https://github.com/oaslananka/kicad-mcp-pro/issues/1706)) ([e94e1cb](https://github.com/oaslananka/kicad-mcp-pro/commit/e94e1cb4e0094313eeb75337e5ec9d21d44c4941))
* **cloud:** stop rejected remote sessions with recovery guidance ([#1708](https://github.com/oaslananka/kicad-mcp-pro/issues/1708)) ([36ee499](https://github.com/oaslananka/kicad-mcp-pro/commit/36ee4995a47134dff944597331ce054a01b4f8f6))

## [4.13.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.12.0...mcp-server-v4.13.0) (2026-11-12)


### Features

* bind optional local capability revision to signed Cloud Connector ([#1692](https://github.com/oaslananka/kicad-mcp-pro/issues/1692)) ([8f41724](https://github.com/oaslananka/kicad-mcp-pro/commit/8f417247f4af8227bd584231f4137611022bcdd8))
* **cloud:** integrate owner-scoped project picker and recovery UX ([#1695](https://github.com/oaslananka/kicad-mcp-pro/issues/1695)) ([d01be44](https://github.com/oaslananka/kicad-mcp-pro/commit/d01be44b831b96c8f6ea3474de402e49062d37b7))
* **cloud:** introduce scoped category-based MCP capability discovery ([#1690](https://github.com/oaslananka/kicad-mcp-pro/issues/1690)) ([bbf743a](https://github.com/oaslananka/kicad-mcp-pro/commit/bbf743aa50db3240b03274015f36bf27078ef951))
* generate versioned local MCP capability contract ([#1691](https://github.com/oaslananka/kicad-mcp-pro/issues/1691)) ([a2d1d5d](https://github.com/oaslananka/kicad-mcp-pro/commit/a2d1d5dd3a6c353f28485bbc633408b63d4d66fc))
* **ux:** unify Cloud and local graphite design system ([#1703](https://github.com/oaslananka/kicad-mcp-pro/issues/1703)) ([6959ec4](https://github.com/oaslananka/kicad-mcp-pro/commit/6959ec4c7438c1a9c380cd2d11c4091af7f58370))


### Bug Fixes

* **cloud:** align project tool discovery with signed Connector claims ([#1693](https://github.com/oaslananka/kicad-mcp-pro/issues/1693)) ([bdaed69](https://github.com/oaslananka/kicad-mcp-pro/commit/bdaed696e4ac7a9abd10fccf40b82719e48bf790))
* **cloud:** explain foreground remote when legacy task is absent ([#1697](https://github.com/oaslananka/kicad-mcp-pro/issues/1697)) ([4e5384d](https://github.com/oaslananka/kicad-mcp-pro/commit/4e5384d023aca8a7d0ef7879ed7bf722439dbf97))
* **cloud:** fail fast when a signed read expires during worker startup ([#1700](https://github.com/oaslananka/kicad-mcp-pro/issues/1700)) ([7ee9b87](https://github.com/oaslananka/kicad-mcp-pro/commit/7ee9b87b394ec19bf7de0768fbdce41c1c4eb6d9))
* **cloud:** preserve pairing status budget across owner retries ([#1701](https://github.com/oaslananka/kicad-mcp-pro/issues/1701)) ([4ab5492](https://github.com/oaslananka/kicad-mcp-pro/commit/4ab5492a4b31fc116049ee393db9e7f8f62c366c))
* **cloud:** recover missing Windows Connector task and verify signed PCB reads ([#1694](https://github.com/oaslananka/kicad-mcp-pro/issues/1694)) ([9c3409b](https://github.com/oaslananka/kicad-mcp-pro/commit/9c3409b1f766f4b7268f11a9bd6476753d623747))
* keep advisory-only project quality findings non-blocking ([#1688](https://github.com/oaslananka/kicad-mcp-pro/issues/1688)) ([9a8aea7](https://github.com/oaslananka/kicad-mcp-pro/commit/9a8aea768b6cef8e75bf42eabc93e10f4df1bbd7))
* **release:** regenerate versioned capability catalog ([#1704](https://github.com/oaslananka/kicad-mcp-pro/issues/1704)) ([ccfa22f](https://github.com/oaslananka/kicad-mcp-pro/commit/ccfa22f92d2f9eb43b5d4db4d152d3da65bb8320))
* truthful DRC exclusions and complete schematic discovery ([#1687](https://github.com/oaslananka/kicad-mcp-pro/issues/1687)) ([a8b96ef](https://github.com/oaslananka/kicad-mcp-pro/commit/a8b96ef047b0925012eace95cb3e8370103d5e9a))

## [4.12.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.11.0...mcp-server-v4.12.0) (2026-11-11)


### Features

* **cloud:** premium product redesign, usage telemetry and connector reliability ([#1683](https://github.com/oaslananka/kicad-mcp-pro/issues/1683)) ([a36251d](https://github.com/oaslananka/kicad-mcp-pro/commit/a36251d63fe7e410c3ebecf4aa87795aba390f42))
* **cloud:** simplify Windows remote onboarding and project permissions ([#1686](https://github.com/oaslananka/kicad-mcp-pro/issues/1686)) ([a9cfbb8](https://github.com/oaslananka/kicad-mcp-pro/commit/a9cfbb864af84f0c3097ada55b953ae18d927306))
* **ux:** comprehensive product UX, onboarding and reliability overhaul ([#1681](https://github.com/oaslananka/kicad-mcp-pro/issues/1681)) ([ea08db6](https://github.com/oaslananka/kicad-mcp-pro/commit/ea08db6f8c28a959ad7ede1ea392d9013a6e8557))


### Bug Fixes

* **cloud:** remove fabricated usage and account data from premium UI ([#1684](https://github.com/oaslananka/kicad-mcp-pro/issues/1684)) ([76e9ae8](https://github.com/oaslananka/kicad-mcp-pro/commit/76e9ae88e11429e6f2fe1f88da5172e62310cfc0))
* **cloud:** route workspace pages through authenticated browser handler ([#1685](https://github.com/oaslananka/kicad-mcp-pro/issues/1685)) ([bd6af20](https://github.com/oaslananka/kicad-mcp-pro/commit/bd6af20a1730dadec716e6c4da394b56cb9bf2d6))


### Documentation

* align installation with browser-only experience ([#1678](https://github.com/oaslananka/kicad-mcp-pro/issues/1678)) ([a7edc2d](https://github.com/oaslananka/kicad-mcp-pro/commit/a7edc2dfe229d52181cda47b3e4eea1b2e2dda33))
* document SPICE simulation workflows and ngspice setup ([#1675](https://github.com/oaslananka/kicad-mcp-pro/issues/1675)) ([47e3d48](https://github.com/oaslananka/kicad-mcp-pro/commit/47e3d485d18195411b4be325065a0d2a7bce8535))

## [4.11.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.10.0...mcp-server-v4.11.0) (2026-11-10)


### Features

* **desktop:** bundled runtime and safe lifecycle maintenance ([#1662](https://github.com/oaslananka/kicad-mcp-pro/issues/1662)) ([4532603](https://github.com/oaslananka/kicad-mcp-pro/commit/45326039501a938245810bfbaf5462406d4eff09))
* **onboarding:** one guided desktop project, AI, and Cloud start ([#1670](https://github.com/oaslananka/kicad-mcp-pro/issues/1670)) ([a4308e0](https://github.com/oaslananka/kicad-mcp-pro/commit/a4308e0f609e67f6648f68f4ae040397fecba867))


### Bug Fixes

* **cloud:** Overhaul cloud web UI/UX with premium modern design ([#1673](https://github.com/oaslananka/kicad-mcp-pro/issues/1673)) ([a0eb0c6](https://github.com/oaslananka/kicad-mcp-pro/commit/a0eb0c6f2986ccd3080ed6553e11ac9cb2286083))
* **opencode:** guide safe V2 config reload after quickstart ([#1668](https://github.com/oaslananka/kicad-mcp-pro/issues/1668)) ([47365fa](https://github.com/oaslananka/kicad-mcp-pro/commit/47365fa8d46c0931fab3c393c068148b736be13f))


### Documentation

* **install:** distinguish merged Golden Path from published GUI ([#1674](https://github.com/oaslananka/kicad-mcp-pro/issues/1674)) ([04faead](https://github.com/oaslananka/kicad-mcp-pro/commit/04faead74da6d69c501ab7efc615cc57df69c989))

## [4.10.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.9.0...mcp-server-v4.10.0) (2026-11-08)


### Features

* **cli:** finish lifecycle UX and native Windows Cloud connector ([#1663](https://github.com/oaslananka/kicad-mcp-pro/issues/1663)) ([87ac915](https://github.com/oaslananka/kicad-mcp-pro/commit/87ac915f91d334d0c947fa6f5105e302b3d1fcbe))


### Bug Fixes

* **ci:** preserve native Windows coverage for analyzed main runs ([#1665](https://github.com/oaslananka/kicad-mcp-pro/issues/1665)) ([8539da2](https://github.com/oaslananka/kicad-mcp-pro/commit/8539da214082cce07fc9609e762b975c1318cb88))
* **security:** whitelist verified post-squash Gitleaks fingerprint ([#1664](https://github.com/oaslananka/kicad-mcp-pro/issues/1664)) ([b93791d](https://github.com/oaslananka/kicad-mcp-pro/commit/b93791dffc0216882eeb572437bd66a6bc65644b))

## [4.9.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.8.1...mcp-server-v4.9.0) (2026-11-07)


### Features

* **desktop:** one-click exact-version recovery from legacy local backend ([#1657](https://github.com/oaslananka/kicad-mcp-pro/issues/1657)) ([4cf6a61](https://github.com/oaslananka/kicad-mcp-pro/commit/4cf6a613f3885b396db4c8fe629b32910f1c7d56))
* **product:** unified local, desktop, web, and cloud experience ([#1658](https://github.com/oaslananka/kicad-mcp-pro/issues/1658)) ([a498b6c](https://github.com/oaslananka/kicad-mcp-pro/commit/a498b6cf78b7b45ab75850ddb57b0a9dc884203b))
* **product:** unify desktop, local web and Cloud onboarding ([#1652](https://github.com/oaslananka/kicad-mcp-pro/issues/1652)) ([e5b6a50](https://github.com/oaslananka/kicad-mcp-pro/commit/e5b6a50a2fbefa9d1bc681698c94d27733a8b234))


### Bug Fixes

* **cloud:** never repin source after ambiguous deploy timeout ([#1654](https://github.com/oaslananka/kicad-mcp-pro/issues/1654)) ([3cc9f9c](https://github.com/oaslananka/kicad-mcp-pro/commit/3cc9f9c3e75f19008f47824f3f91c4699ddb5100))
* **cloud:** route owner device removal through protected HTTP handler ([#1655](https://github.com/oaslananka/kicad-mcp-pro/issues/1655)) ([e138660](https://github.com/oaslananka/kicad-mcp-pro/commit/e138660b5fac9d0a0daaf96f65dea8db3c835271))
* **cloud:** validate production Docker build and recover failed source pin ([#1653](https://github.com/oaslananka/kicad-mcp-pro/issues/1653)) ([75c67f0](https://github.com/oaslananka/kicad-mcp-pro/commit/75c67f0e84749ee2a15b8a1feaaa54c321053b41))

## [4.8.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.8.0...mcp-server-v4.8.1) (2026-11-06)


### Bug Fixes

* **cloud:** guard unsupported pairing and accidental project registration ([#1646](https://github.com/oaslananka/kicad-mcp-pro/issues/1646)) ([23c2a06](https://github.com/oaslananka/kicad-mcp-pro/commit/23c2a0679ddaf600402d7b1968414224e8dd937b))
* **cloud:** make mobile sign-in actions visible without scrolling ([#1648](https://github.com/oaslananka/kicad-mcp-pro/issues/1648)) ([b12d368](https://github.com/oaslananka/kicad-mcp-pro/commit/b12d368875dedf67b94d3f1b54811d88f2b60442))
* **ux:** clarify Cloud sign-in and local/desktop navigation ([#1645](https://github.com/oaslananka/kicad-mcp-pro/issues/1645)) ([1c2cb50](https://github.com/oaslananka/kicad-mcp-pro/commit/1c2cb50c3faba4335307b77475a27752a5768012))

## [4.8.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.7.0...mcp-server-v4.8.0) (2026-11-05)


### Features

* **cloud:** add fail-closed per-project write preflight ([#1616](https://github.com/oaslananka/kicad-mcp-pro/issues/1616)) ([d7d844b](https://github.com/oaslananka/kicad-mcp-pro/commit/d7d844ba6b7a0dd8bae683ef76aa24a1de48d56f))
* **cloud:** add fail-closed per-project write preflight ([#1616](https://github.com/oaslananka/kicad-mcp-pro/issues/1616)) ([5aac4c4](https://github.com/oaslananka/kicad-mcp-pro/commit/5aac4c44c27d273c5170e765b4cd8fee3b2c0fbc))
* **cloud:** atomically reserve approved one-shot write requests ([#1625](https://github.com/oaslananka/kicad-mcp-pro/issues/1625)) ([0fb247a](https://github.com/oaslananka/kicad-mcp-pro/commit/0fb247a188a0ad7bc7a43ccf2b9bf328e404c0a9))
* **cloud:** improve owner onboarding, device cleanup and agent integration ([#1610](https://github.com/oaslananka/kicad-mcp-pro/issues/1610)) ([9e3377a](https://github.com/oaslananka/kicad-mcp-pro/commit/9e3377a86771f839d7696c7a70c94eda49c8a733))
* **cloud:** issue offline signed write proposals ([#1623](https://github.com/oaslananka/kicad-mcp-pro/issues/1623)) ([6ed8bf5](https://github.com/oaslananka/kicad-mcp-pro/commit/6ed8bf5049cb6863931142fbead1ce0d252e2f4b))
* **cloud:** load pinned offline write issuer key safely ([#1626](https://github.com/oaslananka/kicad-mcp-pro/issues/1626)) ([7def230](https://github.com/oaslananka/kicad-mcp-pro/commit/7def23025fd6ae26a5a639e12aba793dfe094e5f))
* **cloud:** pin local trusted write issuer public key ([#1628](https://github.com/oaslananka/kicad-mcp-pro/issues/1628)) ([e65eba3](https://github.com/oaslananka/kicad-mcp-pro/commit/e65eba3ff092cc85d12dd059264806a7e4ef3d31))
* **cloud:** require explicit OAuth consent for project write grants ([#1618](https://github.com/oaslananka/kicad-mcp-pro/issues/1618)) ([44daf5d](https://github.com/oaslananka/kicad-mcp-pro/commit/44daf5d90fbdf57e9f0458a2e04b15b00755bb34))
* **cloud:** reserve signed write proofs atomically in Postgres ([#1624](https://github.com/oaslananka/kicad-mcp-pro/issues/1624)) ([b21b71d](https://github.com/oaslananka/kicad-mcp-pro/commit/b21b71d2c8776e02fad5b67ac0d91e6c59e5ce4e))
* **cloud:** show per-project client grants with immediate revoke ([#1619](https://github.com/oaslananka/kicad-mcp-pro/issues/1619)) ([d1eaa02](https://github.com/oaslananka/kicad-mcp-pro/commit/d1eaa02d33bea7391a9820fd8671f3462681ba82))
* **cloud:** validate bounded offline KiCad write command contract ([#1620](https://github.com/oaslananka/kicad-mcp-pro/issues/1620)) ([60eb34e](https://github.com/oaslananka/kicad-mcp-pro/commit/60eb34ed89217435ea1b6aebbdc40b90ee37af4d))
* **cloud:** validate one-shot signed write proposals offline ([#1622](https://github.com/oaslananka/kicad-mcp-pro/issues/1622)) ([d312ca3](https://github.com/oaslananka/kicad-mcp-pro/commit/d312ca3addf8879fbc99809259483559e798a886))
* **integrations:** prepare hosted Cloud plugin packages for directory review ([#1609](https://github.com/oaslananka/kicad-mcp-pro/issues/1609)) ([e0fdb7d](https://github.com/oaslananka/kicad-mcp-pro/commit/e0fdb7df25a172a00624c680c24cf7cb9139fd49))
* **ui:** production-ready UI/UX redesign, Cloud harmonization, and WCAG AA accessibility ([#1606](https://github.com/oaslananka/kicad-mcp-pro/issues/1606)) ([3b0c8ff](https://github.com/oaslananka/kicad-mcp-pro/commit/3b0c8ff3a0aad2cdaad10cd19886025e20cb7963))


### Bug Fixes

* **cloud:** complete agent discovery metadata and practical onboarding help ([#1614](https://github.com/oaslananka/kicad-mcp-pro/issues/1614)) ([65b2935](https://github.com/oaslananka/kicad-mcp-pro/commit/65b2935e6e9aa1acacf853463d167e30e18c82b8))
* **cloud:** keep agent sitemap canonical and improve discovery accessibility ([#1613](https://github.com/oaslananka/kicad-mcp-pro/issues/1613)) ([46f2bfc](https://github.com/oaslananka/kicad-mcp-pro/commit/46f2bfc446c214e58dce011cc4719caa278fed1a))


### Documentation

* **readme:** replace unstable DeepWiki badge with plain link ([#1612](https://github.com/oaslananka/kicad-mcp-pro/issues/1612)) ([4245633](https://github.com/oaslananka/kicad-mcp-pro/commit/4245633730fedcb03de05c436e8d2050aff77144))
* **release:** include final engineering review in 4.7.0 notes ([#1604](https://github.com/oaslananka/kicad-mcp-pro/issues/1604)) ([cfed847](https://github.com/oaslananka/kicad-mcp-pro/commit/cfed8476ed4ba7e846edb29806f11b29b9d0c518))

## [4.7.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.6.1...mcp-server-v4.7.0) (2026-11-03)


### Features

* **review:** integrate engineering findings, coverage, and acceptance evidence into project reports and workflows ([#1587](https://github.com/oaslananka/kicad-mcp-pro/issues/1587)) ([#1599](https://github.com/oaslananka/kicad-mcp-pro/pull/1599)) ([088ef95](https://github.com/oaslananka/kicad-mcp-pro/commit/088ef9598fe1069dfa5464c8ba2eb160334d4d22))
* **cli:** add local-first MCP quickstart ([#1575](https://github.com/oaslananka/kicad-mcp-pro/issues/1575)) ([17e1fa5](https://github.com/oaslananka/kicad-mcp-pro/commit/17e1fa5b477759095854ca2f1a2c98018edf674a))
* **cloud:** stage signed one-shot owner read and native DRC counts ([#1513](https://github.com/oaslananka/kicad-mcp-pro/issues/1513)) ([65c7d2b](https://github.com/oaslananka/kicad-mcp-pro/commit/65c7d2b3f9ffe615b3c0d94177c30df550979962))
* **cloud:** unify hosted MCP and scoped local project workers ([#1571](https://github.com/oaslananka/kicad-mcp-pro/issues/1571)) ([849a63a](https://github.com/oaslananka/kicad-mcp-pro/commit/849a63ad09484c5c64925cafc0f7859d9725b477))
* **review:** add a versioned rule catalog and context-aware assessment model ([#1579](https://github.com/oaslananka/kicad-mcp-pro/issues/1579)) ([#1590](https://github.com/oaslananka/kicad-mcp-pro/issues/1590)) ([a4297f1](https://github.com/oaslananka/kicad-mcp-pro/commit/a4297f15232b1bee0441c831b17d6b256a26f5ab))
* **review:** assess DFM, DFA, DFT, BOM and bring-up evidence against versioned profiles ([#1586](https://github.com/oaslananka/kicad-mcp-pro/issues/1586)) ([#1598](https://github.com/oaslananka/kicad-mcp-pro/issues/1598)) ([ae38b52](https://github.com/oaslananka/kicad-mcp-pro/commit/ae38b525360e7cee18b55f0ef94e6a84614f97e3))
* **review:** bind electrical, power, derating and thermal checks to explicit design contracts ([#1584](https://github.com/oaslananka/kicad-mcp-pro/issues/1584)) ([#1596](https://github.com/oaslananka/kicad-mcp-pro/issues/1596)) ([39ea8f2](https://github.com/oaslananka/kicad-mcp-pro/commit/39ea8f257ddf746a504c8fc021f600ae10edb1d8))
* **review:** bind review coverage and evidence freshness to workflow decisions ([#1580](https://github.com/oaslananka/kicad-mcp-pro/issues/1580)) ([#1591](https://github.com/oaslananka/kicad-mcp-pro/issues/1591)) ([ad38103](https://github.com/oaslananka/kicad-mcp-pro/commit/ad38103476e8624dd88c7fd76cd4677db22a7ac4))
* **review:** implement safe invariant-preserving visual quality review ([#1583](https://github.com/oaslananka/kicad-mcp-pro/issues/1583)) ([#1594](https://github.com/oaslananka/kicad-mcp-pro/issues/1594)) ([ffd7d41](https://github.com/oaslananka/kicad-mcp-pro/commit/ffd7d41aa957ea8d34e6c265d49d0ebe6c86bc5d))
* **review:** import external analysis evidence with provenance and validity checks ([#1585](https://github.com/oaslananka/kicad-mcp-pro/issues/1585)) ([#1597](https://github.com/oaslananka/kicad-mcp-pro/issues/1597)) ([acfd4ca](https://github.com/oaslananka/kicad-mcp-pro/commit/acfd4cabcfc700d0b1ebd11fa76cb2ac071726c5))


### Bug Fixes

* **eval:** restore documented reference preflight invocation ([#1569](https://github.com/oaslananka/kicad-mcp-pro/issues/1569)) ([dc13042](https://github.com/oaslananka/kicad-mcp-pro/commit/dc13042d6ee5d430bc7480c4bc76917aad317f0a))
* **opencode:** support v2 MCP setup and retain v1 configs ([#1567](https://github.com/oaslananka/kicad-mcp-pro/issues/1567)) ([f208e80](https://github.com/oaslananka/kicad-mcp-pro/commit/f208e8083920ba0775663c1a300a7573a717956d))
* **parity:** mark swap intents as partial coverage ([#1577](https://github.com/oaslananka/kicad-mcp-pro/issues/1577)) ([639ae9b](https://github.com/oaslananka/kicad-mcp-pro/commit/639ae9be7051d74c9eb9f092416a957a908146fa))
* **pcb:** preserve footprint orientation on position-only moves ([#1576](https://github.com/oaslananka/kicad-mcp-pro/issues/1576)) ([fa06e75](https://github.com/oaslananka/kicad-mcp-pro/commit/fa06e758f9eb50231d450db047ffb7d4cfc548d1))
* **pcb:** validate critical placement using actual pin and net connectivity ([#1582](https://github.com/oaslananka/kicad-mcp-pro/issues/1582)) ([#1593](https://github.com/oaslananka/kicad-mcp-pro/issues/1593)) ([fff3c5b](https://github.com/oaslananka/kicad-mcp-pro/commit/fff3c5b41fdf3c8af94a5685b85c5d7c90d6961e))
* **review:** separate routing style preferences from electrical correctness ([#1581](https://github.com/oaslananka/kicad-mcp-pro/issues/1581)) ([#1592](https://github.com/oaslananka/kicad-mcp-pro/issues/1592)) ([b9f4530](https://github.com/oaslananka/kicad-mcp-pro/commit/b9f4530355598dd4dfaf930fe43cd8e07bece07e))
* **review:** validate connector mating direction and mechanical acceptance contract ([#1393](https://github.com/oaslananka/kicad-mcp-pro/issues/1393)) ([#1595](https://github.com/oaslananka/kicad-mcp-pro/issues/1595)) ([fc0ccd6](https://github.com/oaslananka/kicad-mcp-pro/commit/fc0ccd64838e778813f721559e96e1db81fb1458))


### Documentation

* add GitGem and DeepWiki badges to README ([#1601](https://github.com/oaslananka/kicad-mcp-pro/issues/1601)) ([d73cb30](https://github.com/oaslananka/kicad-mcp-pro/commit/d73cb30cbb404ddc70209011a4249d304360c5ec))
* link engineering baseline tests to source ([#1602](https://github.com/oaslananka/kicad-mcp-pro/issues/1602)) ([f9e5486](https://github.com/oaslananka/kicad-mcp-pro/commit/f9e5486b444411a80a516808fe100a7075d66f75))

## [4.6.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.6.0...mcp-server-v4.6.1) (2026-11-01)


### Bug Fixes

* **container:** remove unused pip from runtime image ([#1565](https://github.com/oaslananka/kicad-mcp-pro/issues/1565)) ([64abc91](https://github.com/oaslananka/kicad-mcp-pro/commit/64abc911f9e672aafc32215397eca7a319639ae3))

## [4.6.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.5.0...mcp-server-v4.6.0) (2026-11-01)


### Features

* **cloud:** isolate owner-verified device pairing from remote reads ([#1546](https://github.com/oaslananka/kicad-mcp-pro/issues/1546)) ([357adc4](https://github.com/oaslananka/kicad-mcp-pro/commit/357adc433d2a8173bced62064804e980b24f2116))
* **release:** prepare signed container build-source evidence ([#1559](https://github.com/oaslananka/kicad-mcp-pro/issues/1559)) ([8f9299c](https://github.com/oaslananka/kicad-mcp-pro/commit/8f9299c1b271185a7b59704546e8d74fcd7f5cb7))
* **release:** prepare signed MCP Registry evidence without publishing ([#1558](https://github.com/oaslananka/kicad-mcp-pro/issues/1558)) ([f368127](https://github.com/oaslananka/kicad-mcp-pro/commit/f368127aa4694516bf0a77f6c319e23c9e760e3f))
* **release:** prepare signed npm draft artifacts without publishing ([#1557](https://github.com/oaslananka/kicad-mcp-pro/issues/1557)) ([dfea0e7](https://github.com/oaslananka/kicad-mcp-pro/commit/dfea0e7b853aa207377044c44e16c04e8cd85206))


### Bug Fixes

* **mcp:** annotate reviewed read-only discovery tools ([#1538](https://github.com/oaslananka/kicad-mcp-pro/issues/1538)) ([dd9a343](https://github.com/oaslananka/kicad-mcp-pro/commit/dd9a343c1d15bb24077fca82112f052297353f6a))
* **release:** attest GUI SLSA provenance separately from SBOM ([#1536](https://github.com/oaslananka/kicad-mcp-pro/issues/1536)) ([88c30a1](https://github.com/oaslananka/kicad-mcp-pro/commit/88c30a1c5b8f6d29886bdb361bb0ce751101b17f))
* **release:** bind draft identity to requested numeric release ([#1539](https://github.com/oaslananka/kicad-mcp-pro/issues/1539)) ([0205826](https://github.com/oaslananka/kicad-mcp-pro/commit/02058265b9b25bd450e3ca9fa4a486a69d381426))
* **release:** bind draft owner evidence to dispatch actor ([#1552](https://github.com/oaslananka/kicad-mcp-pro/issues/1552)) ([e3c3dd6](https://github.com/oaslananka/kicad-mcp-pro/commit/e3c3dd62406935f019cbd17b9bf2c1529d083915))
* **release:** gate draft family calls on owner approval ([#1556](https://github.com/oaslananka/kicad-mcp-pro/issues/1556)) ([fdcd234](https://github.com/oaslananka/kicad-mcp-pro/commit/fdcd23457ddf673225d05927735987c45bc4fbee))
* **release:** preserve pending requests in owner queue ([#1550](https://github.com/oaslananka/kicad-mcp-pro/issues/1550)) ([c72f8bb](https://github.com/oaslananka/kicad-mcp-pro/commit/c72f8bb71f4d5af58b12d915112db411401fe630))
* **release:** prevent early Release Please publication in draft mode ([#1548](https://github.com/oaslananka/kicad-mcp-pro/issues/1548)) ([bed225b](https://github.com/oaslananka/kicad-mcp-pro/commit/bed225b0d7bc5e9d726b223c0af8476bdbd4dd10))
* **release:** recheck draft identity between asset uploads ([#1537](https://github.com/oaslananka/kicad-mcp-pro/issues/1537)) ([6bcbe41](https://github.com/oaslananka/kicad-mcp-pro/commit/6bcbe41723972dce2b004421254c68f8a74b2069))
* **release:** recheck draft inventory after owner evidence ([#1551](https://github.com/oaslananka/kicad-mcp-pro/issues/1551)) ([98c363f](https://github.com/oaslananka/kicad-mcp-pro/commit/98c363f6ff291a37d58b6c79fdd8ab32bf56916a))
* **release:** reject draft asset drift between uploads ([#1554](https://github.com/oaslananka/kicad-mcp-pro/issues/1554)) ([7460fa4](https://github.com/oaslananka/kicad-mcp-pro/commit/7460fa4f3f139b4db6934bfdf12e811cc384b19a))
* **release:** reject independent dispatch after draft cutover ([#1541](https://github.com/oaslananka/kicad-mcp-pro/issues/1541)) ([902a54b](https://github.com/oaslananka/kicad-mcp-pro/commit/902a54bba65b00e737a96cf54744de207f4f95c6))
* **release:** require durable owner concurrency at draft cutover ([#1545](https://github.com/oaslananka/kicad-mcp-pro/issues/1545)) ([331a82c](https://github.com/oaslananka/kicad-mcp-pro/commit/331a82c116036558da3b61f7c5acaa47c43f9346))
* **release:** require explicit uploaded draft asset state ([#1540](https://github.com/oaslananka/kicad-mcp-pro/issues/1540)) ([41ec08d](https://github.com/oaslananka/kicad-mcp-pro/commit/41ec08d8914957026c2eb8d1c4246bf0c7f71a23))
* **release:** restrict manual publication recovery to owner ([#1553](https://github.com/oaslananka/kicad-mcp-pro/issues/1553)) ([e436a0f](https://github.com/oaslananka/kicad-mcp-pro/commit/e436a0f123a520f787628be90e7b88c427284f54))
* **release:** validate intermediate draft before asset download ([#1542](https://github.com/oaslananka/kicad-mcp-pro/issues/1542)) ([b676800](https://github.com/oaslananka/kicad-mcp-pro/commit/b67680009151959bc4e6cc984b179ec86fc090e8))
* **release:** validate Python and PCM evidence before draft assembly ([#1547](https://github.com/oaslananka/kicad-mcp-pro/issues/1547)) ([dab4d77](https://github.com/oaslananka/kicad-mcp-pro/commit/dab4d77a854110193237f6799c9515615c4abddd))
* **release:** verify draft owner calls every publisher ([#1555](https://github.com/oaslananka/kicad-mcp-pro/issues/1555)) ([1339b71](https://github.com/oaslananka/kicad-mcp-pro/commit/1339b71d3eed1c23607c5afce77b72138f545f43))
* **setup:** align generated Codex config with readonly default ([#1564](https://github.com/oaslananka/kicad-mcp-pro/issues/1564)) ([fb4fa8a](https://github.com/oaslananka/kicad-mcp-pro/commit/fb4fa8a90eebfc558c1fd2c15a763ee16afdfed8))
* **setup:** support Gemini CLI project-local MCP configuration ([#1560](https://github.com/oaslananka/kicad-mcp-pro/issues/1560)) ([3d30d96](https://github.com/oaslananka/kicad-mcp-pro/commit/3d30d96220ce9fab0db95b3006463aa7c076b3c9))

## [4.5.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.4.0...mcp-server-v4.5.0) (2026-10-30)


### Features

* **companion:** compact edge-aligned PCB sidecar ([#1509](https://github.com/oaslananka/kicad-mcp-pro/issues/1509)) ([82ac646](https://github.com/oaslananka/kicad-mcp-pro/commit/82ac6462bb009ad13f891557cd1c56baada71ddd))
* **pcb:** distinguish raw track segments from routing ([#1517](https://github.com/oaslananka/kicad-mcp-pro/issues/1517)) ([f529408](https://github.com/oaslananka/kicad-mcp-pro/commit/f5294080b2c21779857a3b6cac6932614705f244))
* **release:** add non-publishing reusable MCPB preparation ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1471](https://github.com/oaslananka/kicad-mcp-pro/issues/1471)) ([8024d2c](https://github.com/oaslananka/kicad-mcp-pro/commit/8024d2c69bc14f14cea756fe287a8212f2a26333))
* **release:** add read-only four-family draft producer caller ([#1484](https://github.com/oaslananka/kicad-mcp-pro/issues/1484)) ([fa5c00e](https://github.com/oaslananka/kicad-mcp-pro/commit/fa5c00ee766623ef3dc766c506fd51bbb4957885))
* **release:** add schema SLSA provenance and exact reusable signer verification ([#1483](https://github.com/oaslananka/kicad-mcp-pro/issues/1483)) ([f9b5d28](https://github.com/oaslananka/kicad-mcp-pro/commit/f9b5d2806916dafc0710371c66ca671c1ceb27c1))
* **release:** add source-bound prepare-only KiCad PCM workflow ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1474](https://github.com/oaslananka/kicad-mcp-pro/issues/1474)) ([e97a91f](https://github.com/oaslananka/kicad-mcp-pro/commit/e97a91f1ac2480df17904684b24a5d47c30d48f2))
* **release:** add source-bound prepare-only Protocol Schemas workflow ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1475](https://github.com/oaslananka/kicad-mcp-pro/issues/1475)) ([9269c2f](https://github.com/oaslananka/kicad-mcp-pro/commit/9269c2f2a1b86281f3e0f57792abcfa8a065e40f))
* **release:** compose exact reusable producer signed package evidence ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1488](https://github.com/oaslananka/kicad-mcp-pro/issues/1488)) ([57c0efb](https://github.com/oaslananka/kicad-mcp-pro/commit/57c0efb1f072f5fffbf1f527ee2348448705e32d))
* **release:** compose read-only draft owner readiness gate ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1463](https://github.com/oaslananka/kicad-mcp-pro/issues/1463)) ([927c86e](https://github.com/oaslananka/kicad-mcp-pro/commit/927c86efee8e5eb4f6e806ca363b07f362389376))
* **release:** fail closed on incomplete draft asset families ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1462](https://github.com/oaslananka/kicad-mcp-pro/issues/1462)) ([f03b478](https://github.com/oaslananka/kicad-mcp-pro/commit/f03b478f597d4b3e8c6d99827a2152b73077a122))
* **release:** prepare Python artifacts without publishing ([#1473](https://github.com/oaslananka/kicad-mcp-pro/issues/1473)) ([51f1002](https://github.com/oaslananka/kicad-mcp-pro/commit/51f10024a36dc4cd658e25f58a9df8d598bc0593))
* **release:** read-only draft owner-run identity preflight ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1454](https://github.com/oaslananka/kicad-mcp-pro/issues/1454)) ([555e53f](https://github.com/oaslananka/kicad-mcp-pro/commit/555e53f88953bb2d074eb662dbd9163cb792b061))
* **release:** safely extract reusable producer ZIP roles including schemas ([#1487](https://github.com/oaslananka/kicad-mcp-pro/issues/1487)) ([6b87709](https://github.com/oaslananka/kicad-mcp-pro/commit/6b877091c3b1ec5b29c134941a69d4903230e7c9))
* **release:** safely stage missing assets on existing drafts ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1444](https://github.com/oaslananka/kicad-mcp-pro/issues/1444)) ([74cc3ae](https://github.com/oaslananka/kicad-mcp-pro/commit/74cc3aed1e873a77c7425955c7451d9d5cbec20d))
* **release:** verify exact reusable caller archive receipts read-only ([#1485](https://github.com/oaslananka/kicad-mcp-pro/issues/1485)) ([cc8b382](https://github.com/oaslananka/kicad-mcp-pro/commit/cc8b382c05735517bb13c79bc4b40766c9356854))
* **release:** verify reusable producer job metadata without publishing ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1486](https://github.com/oaslananka/kicad-mcp-pro/issues/1486)) ([1783236](https://github.com/oaslananka/kicad-mcp-pro/commit/17832361be6518f5746a09203709fb683e82085c))
* **release:** verify reusable workflow signer with strict opt-in profile ([#1482](https://github.com/oaslananka/kicad-mcp-pro/issues/1482)) ([1b62977](https://github.com/oaslananka/kicad-mcp-pro/commit/1b62977ab37e5175039d5e4c02c66955c08a4a1e))
* **release:** verify signed draft producer bundles and safely assemble owner assets ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1477](https://github.com/oaslananka/kicad-mcp-pro/issues/1477)) ([9e99a50](https://github.com/oaslananka/kicad-mcp-pro/commit/9e99a50046c307b3dbcc32be7120f928c3ee307b))
* **validation:** per-net unconnected diagnostics and zone-fill verification in the PCB gate ([#1519](https://github.com/oaslananka/kicad-mcp-pro/issues/1519)) ([d426565](https://github.com/oaslananka/kicad-mcp-pro/commit/d426565ce214c50bbba7419cf242f151fd52ac44))


### Bug Fixes

* **agents:** pin Gemini extension to matching PyPI version ([#1504](https://github.com/oaslananka/kicad-mcp-pro/issues/1504)) ([87b397b](https://github.com/oaslananka/kicad-mcp-pro/commit/87b397b9d365ef0cb25d9382b1870525cbfb3f67))
* **agents:** validate native smoke evidence without arbitrary file paths ([68cd90a](https://github.com/oaslananka/kicad-mcp-pro/commit/68cd90a22a003b1bd12921a802b61ad0797eacec))
* **ci:** sync OSV reporter pin and regression contract ([#1510](https://github.com/oaslananka/kicad-mcp-pro/issues/1510)) ([bee4e3a](https://github.com/oaslananka/kicad-mcp-pro/commit/bee4e3a1c52ed5c2d5622b94d7ddc9273a7acaef))
* **companion:** reject failed MCP responses ([#1506](https://github.com/oaslananka/kicad-mcp-pro/issues/1506)) ([5d424b0](https://github.com/oaslananka/kicad-mcp-pro/commit/5d424b0ddfdd93746c4020923b94c72a58d06813))
* **deps:** apply reviewed patch upgrades ([#1449](https://github.com/oaslananka/kicad-mcp-pro/issues/1449)) ([#1456](https://github.com/oaslananka/kicad-mcp-pro/issues/1456)) ([73c20ea](https://github.com/oaslananka/kicad-mcp-pro/commit/73c20ea4a7647efaac7ad623bc63fc4333202d4b))
* **deps:** defer incompatible Python Docker feature-line updates ([#1505](https://github.com/oaslananka/kicad-mcp-pro/issues/1505)) ([7d63fda](https://github.com/oaslananka/kicad-mcp-pro/commit/7d63fda6c112397f95b7c976e53f0ca0c967a450))
* **deps:** update pinned pnpm 11 to 11.28.6 ([#1460](https://github.com/oaslananka/kicad-mcp-pro/issues/1460)) ([c2dd91e](https://github.com/oaslananka/kicad-mcp-pro/commit/c2dd91ebb78fa7c46afa5a0b94da738e8dd0ccd4))
* **dfm:** measure off-center PTH annular clearance ([#1516](https://github.com/oaslananka/kicad-mcp-pro/issues/1516)) ([6ddf09d](https://github.com/oaslananka/kicad-mcp-pro/commit/6ddf09d8e6bf81a2f70a0ec63151698dcce28af3))
* **evals:** fail closed on unsafe reference attempt scratch capacity ([#1515](https://github.com/oaslananka/kicad-mcp-pro/issues/1515)) ([305f37e](https://github.com/oaslananka/kicad-mcp-pro/commit/305f37e9c4652f75ad45db9e02ca870c9c01a16b))
* **pcb:** honor schematic field placeholder version semantics ([#1318](https://github.com/oaslananka/kicad-mcp-pro/issues/1318)) ([#1530](https://github.com/oaslananka/kicad-mcp-pro/issues/1530)) ([857b52a](https://github.com/oaslananka/kicad-mcp-pro/commit/857b52adf93dee8d691cea85a8d90f5f4b8229bd))
* **release:** detect attached API body arguments in immutability ratchet ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1469](https://github.com/oaslananka/kicad-mcp-pro/issues/1469)) ([631dc92](https://github.com/oaslananka/kicad-mcp-pro/commit/631dc928c439d5723c6a3260c6364b41dffba994))
* **release:** keep Gemini evidence valid across version bumps ([#1531](https://github.com/oaslananka/kicad-mcp-pro/issues/1531)) ([1a4cc78](https://github.com/oaslananka/kicad-mcp-pro/commit/1a4cc782c5f1233a803b1d480603277321324ffb))
* **release:** physically isolate Python and MCPB artifact preparation ([#1476](https://github.com/oaslananka/kicad-mcp-pro/issues/1476)) ([fb004fc](https://github.com/oaslananka/kicad-mcp-pro/commit/fb004fc3dff5d8746511be49548676e331c5d253))
* **release:** pin MCPB and schema preparation to exact protected tag refs ([#1480](https://github.com/oaslananka/kicad-mcp-pro/issues/1480)) ([20c40bb](https://github.com/oaslananka/kicad-mcp-pro/commit/20c40bb7d73c2bd8ca02070bfd75436a17dc4a48))
* **release:** retain historical Gemini host evidence across version bumps ([#1533](https://github.com/oaslananka/kicad-mcp-pro/issues/1533)) ([6f150ea](https://github.com/oaslananka/kicad-mcp-pro/commit/6f150eabfcee4cc42fe22f50121e2728f5992a03))
* **release:** safely classify Release Please draft manifest releases ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1453](https://github.com/oaslananka/kicad-mcp-pro/issues/1453)) ([270e64a](https://github.com/oaslananka/kicad-mcp-pro/commit/270e64aad0f5a9249f032c5611c6f272a0b065df))
* **release:** sign SLSA provenance for Python, npm, and schemas ([#1472](https://github.com/oaslananka/kicad-mcp-pro/issues/1472)) ([f6f01ae](https://github.com/oaslananka/kicad-mcp-pro/commit/f6f01aeeb010618961581fc60dcf049ddfc0992d))
* **routing:** report track writes as unverified until checked ([#1520](https://github.com/oaslananka/kicad-mcp-pro/issues/1520)) ([c1496bf](https://github.com/oaslananka/kicad-mcp-pro/commit/c1496bf7a66a54db580c456d1c00b233cf86b0cd))
* **security:** patch dnspython and refresh compatible Python dependencies ([e6f89dd](https://github.com/oaslananka/kicad-mcp-pro/commit/e6f89ddd04fbf7a3ac037f0254f692c91448fb21))
* **security:** patch FastMCP 4.1.2 and preserve all uv PURL variants ([#1448](https://github.com/oaslananka/kicad-mcp-pro/issues/1448)) ([5c8f68c](https://github.com/oaslananka/kicad-mcp-pro/commit/5c8f68cedd48f85797efa934e0a1e8ed603c346f))
* **security:** pin Node.js 24.22.1 across toolchain ([#1461](https://github.com/oaslananka/kicad-mcp-pro/issues/1461)) ([8c04842](https://github.com/oaslananka/kicad-mcp-pro/commit/8c04842e5300e801f28db6f70ce429842ff0c830))
* **security:** pin Python 3.14.9 slim Docker bases ([#1455](https://github.com/oaslananka/kicad-mcp-pro/issues/1455)) ([a1b2990](https://github.com/oaslananka/kicad-mcp-pro/commit/a1b299005a486e91dd378b95af2d7e101368c793))
* **security:** pin uv 0.13.5 with repaired CA trust ([#1458](https://github.com/oaslananka/kicad-mcp-pro/issues/1458)) ([4391ed4](https://github.com/oaslananka/kicad-mcp-pro/commit/4391ed4925ba64edfaef52dce41061ff83064e37))
* **security:** preserve unfiltered weekly OSV inventory ([#1465](https://github.com/oaslananka/kicad-mcp-pro/issues/1465)) ([d830b5d](https://github.com/oaslananka/kicad-mcp-pro/commit/d830b5de9d1813b88b1a929a04de0016c228f96a))
* **security:** raise fast-uri lockfile overrides to 3.1.9 ([#1447](https://github.com/oaslananka/kicad-mcp-pro/issues/1447)) ([59683b3](https://github.com/oaslananka/kicad-mcp-pro/commit/59683b368600cb1b892c814fedb9b76e6eb11d5c))
* **security:** require patched GitHub CLI for exact attestation signer identity ([#1179](https://github.com/oaslananka/kicad-mcp-pro/issues/1179)) ([#1481](https://github.com/oaslananka/kicad-mcp-pro/issues/1481)) ([1bec0c1](https://github.com/oaslananka/kicad-mcp-pro/commit/1bec0c131e242217cc30c157d5a91335b065619d))
* **security:** run pinned OSV directly to avoid reusable job startup failure ([#1452](https://github.com/oaslananka/kicad-mcp-pro/issues/1452)) ([622acdd](https://github.com/oaslananka/kicad-mcp-pro/commit/622acdd998d5e84b7f33023ead7210117dd01db0))
* **security:** update development Python to 3.13.17 ([#1459](https://github.com/oaslananka/kicad-mcp-pro/issues/1459)) ([b00a54b](https://github.com/oaslananka/kicad-mcp-pro/commit/b00a54b6fa848c58d8f50df9211cf870754bde72))
* **security:** update pypdf to 6.21.2 for three high advisories ([#1445](https://github.com/oaslananka/kicad-mcp-pro/issues/1445)) ([2925686](https://github.com/oaslananka/kicad-mcp-pro/commit/2925686e6b89268e6329244cfde855173070fc8b))
* **security:** upgrade Alpine runtime to Python 3.14.9 ([#1457](https://github.com/oaslananka/kicad-mcp-pro/issues/1457)) ([54a2704](https://github.com/oaslananka/kicad-mcp-pro/commit/54a270491f5b4df8e4f44a9b83561d738ec8c863))


### Documentation

* **agents:** archive partial Gemini pinned native evidence ([#1511](https://github.com/oaslananka/kicad-mcp-pro/issues/1511)) ([7c18dfa](https://github.com/oaslananka/kicad-mcp-pro/commit/7c18dfa071b74e12e4d09027b86fe799ed7bd6c9))
* **agents:** record bounded Windows Codex native readonly evidence ([#1492](https://github.com/oaslananka/kicad-mcp-pro/issues/1492)) ([4b09ab3](https://github.com/oaslananka/kicad-mcp-pro/commit/4b09ab39e34f80b1e38bdbf5ee560450cdd5155e))
* **deps:** reconcile Renovate pilot security alert snapshot ([#1489](https://github.com/oaslananka/kicad-mcp-pro/issues/1489)) ([69e0433](https://github.com/oaslananka/kicad-mcp-pro/commit/69e04336f3e50e707a9c64c06f6f63d0adfc0d44))
* document schematic authoring, autorouting, dashboard, and macOS setup ([#1514](https://github.com/oaslananka/kicad-mcp-pro/issues/1514)) ([2f521e3](https://github.com/oaslananka/kicad-mcp-pro/commit/2f521e377e7be7a1f4f93a41552bafec6f0e449f))

## [4.4.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.3.0...mcp-server-v4.4.0) (2026-10-24)


### Features

* **compat:** qualify KiCad 10.0.7 with explicit IPC exceptions ([#1432](https://github.com/oaslananka/kicad-mcp-pro/issues/1432)) ([c2f2fe7](https://github.com/oaslananka/kicad-mcp-pro/commit/c2f2fe7d10ca609b5265cff6873086c824ed18a0))
* **engineering:** add explicit connector mating intent and 2D placement acceptance ([#1396](https://github.com/oaslananka/kicad-mcp-pro/issues/1396)) ([91513e0](https://github.com/oaslananka/kicad-mcp-pro/commit/91513e0f2ec339487e58d50806bf39203698f946))
* **eval:** observe isolated KiCad PCB IPC process without editing ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([c79bc02](https://github.com/oaslananka/kicad-mcp-pro/commit/c79bc023c8b4d912c2ff6518bada9d31fdbd530f))
* **evals:** add narrow MCP schematic wire recovery to reviewed benchmark phase ([#1389](https://github.com/oaslananka/kicad-mcp-pro/issues/1389)) ([3fe120a](https://github.com/oaslananka/kicad-mcp-pro/commit/3fe120af2c2e4877c4efbcd40659c7e46d95d457))
* **evals:** automatically attest live reviewed Ops MCP tool inventory ([#1385](https://github.com/oaslananka/kicad-mcp-pro/issues/1385)) ([85cd50a](https://github.com/oaslananka/kicad-mcp-pro/commit/85cd50a4a67e2a37a5326726c36421f4ccb3c278))
* **evals:** gate ChatGPT–Ops reference benchmark handoff ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1341](https://github.com/oaslananka/kicad-mcp-pro/issues/1341)) ([4a40ef9](https://github.com/oaslananka/kicad-mcp-pro/commit/4a40ef9f7babdbbe4dcd6ac9d4687bde5f3b44ff))
* **evals:** gate first reference agent execution on preflight and cost approval ([#1230](https://github.com/oaslananka/kicad-mcp-pro/issues/1230)) ([ee60c03](https://github.com/oaslananka/kicad-mcp-pro/commit/ee60c037a25187b6d2487b45d085781c6986f25b))
* **evals:** reconcile independent Ops Gateway audits with MCP traces ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1356](https://github.com/oaslananka/kicad-mcp-pro/issues/1356)) ([95f9906](https://github.com/oaslananka/kicad-mcp-pro/commit/95f990656bad14b892b280411b2819532cd7d94c))
* **evals:** reconcile Ops client and server tool metadata ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1352](https://github.com/oaslananka/kicad-mcp-pro/issues/1352)) ([d35a753](https://github.com/oaslananka/kicad-mcp-pro/commit/d35a753a2c28ad87d25cbd1b1d9ed6e9db8012d9))
* **evals:** record ChatGPT Ops MCP tool evidence ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1344](https://github.com/oaslananka/kicad-mcp-pro/issues/1344)) ([0623aac](https://github.com/oaslananka/kicad-mcp-pro/commit/0623aac28de4ed46feb24f9a3012e5bb66da194e))
* **evals:** report complete reference attempt histories without cherry-picking ([#1229](https://github.com/oaslananka/kicad-mcp-pro/issues/1229)) ([555225d](https://github.com/oaslananka/kicad-mcp-pro/commit/555225da047fbf26d1d9176af16c6da135cee1a3))
* **evals:** validate ChatGPT Ops server tool traces ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1350](https://github.com/oaslananka/kicad-mcp-pro/issues/1350)) ([6579237](https://github.com/oaslananka/kicad-mcp-pro/commit/6579237d4549145624c3044642e6d358f6cb50c9))
* **kicad:** native IPC Companion plugin for PCB Editor ([#1316](https://github.com/oaslananka/kicad-mcp-pro/issues/1316)) ([4b7b1ce](https://github.com/oaslananka/kicad-mcp-pro/commit/4b7b1ce9b8a128d69d7e748db562fdd50cc856b6))
* **parity:** elevate KiCad capability parity to 80.5% with verified phase 1 promotions ([#1368](https://github.com/oaslananka/kicad-mcp-pro/issues/1368)) ([700382b](https://github.com/oaslananka/kicad-mcp-pro/commit/700382b024551c4215180b43addc10b4441e4b27))
* **qa:** production-grade advanced quality assurance and CI/CD hardening ([#1362](https://github.com/oaslananka/kicad-mcp-pro/issues/1362)) ([e5ac251](https://github.com/oaslananka/kicad-mcp-pro/commit/e5ac2511896df525247225f4403bf96d4bc31b04))
* **release:** inventory and ratchet post-publication release asset mutations ([#1436](https://github.com/oaslananka/kicad-mcp-pro/issues/1436)) ([b158c65](https://github.com/oaslananka/kicad-mcp-pro/commit/b158c659346c768da5fe5dcfab158a34ab2c7f1c))


### Bug Fixes

* **canary:** compare KiCad board geometry from locale-neutral JSON stats ([#1387](https://github.com/oaslananka/kicad-mcp-pro/issues/1387)) ([b54df51](https://github.com/oaslananka/kicad-mcp-pro/commit/b54df517ad0960a0862ec3dd280f886549580327))
* **ci:** make required SonarCloud Scan fail on Quality Gate rejection ([#1301](https://github.com/oaslananka/kicad-mcp-pro/issues/1301)) ([abf2ac6](https://github.com/oaslananka/kicad-mcp-pro/commit/abf2ac67f3232a320c96212a5132d6f22430659e))
* **ci:** pin KiCad 10.0.6 AppImage and matched symbols for canaries ([#1397](https://github.com/oaslananka/kicad-mcp-pro/issues/1397)) ([ad48f96](https://github.com/oaslananka/kicad-mcp-pro/commit/ad48f96df9c31a441ba8c3ecd091ac474e079d07))
* **ci:** retry release provenance GitHub API reads without bypassing authorization ([#1406](https://github.com/oaslananka/kicad-mcp-pro/issues/1406)) ([b894b25](https://github.com/oaslananka/kicad-mcp-pro/commit/b894b259b0452c50ac71c901bec03cd3b90883b2))
* **companion:** permit memory-only Studio sync in readonly mode ([#1320](https://github.com/oaslananka/kicad-mcp-pro/issues/1320)) ([0769038](https://github.com/oaslananka/kicad-mcp-pro/commit/0769038ceaa89b468447e532b911230c9e937700))
* **compat:** pin official KiCad 10.0.7 Windows installer digest ([#1233](https://github.com/oaslananka/kicad-mcp-pro/issues/1233)) ([ef5c8df](https://github.com/oaslananka/kicad-mcp-pro/commit/ef5c8df7de0dee646b34d8356ddf31b033c1d1e6))
* **compat:** reuse vetted native runner for ERC units probe ([#1237](https://github.com/oaslananka/kicad-mcp-pro/issues/1237)) ([f0a7728](https://github.com/oaslananka/kicad-mcp-pro/commit/f0a77283a5963138a3503ea5dfdf1a7961ca20f6))
* **deps:** adopt patched GitPython and pypdf security versions ([ccbab9e](https://github.com/oaslananka/kicad-mcp-pro/commit/ccbab9ee19c802b28094b2d5fc3e5f54e478540e))
* **deps:** patch OpenTelemetry API and ChatGPT app ip-address advisories ([c736824](https://github.com/oaslananka/kicad-mcp-pro/commit/c736824a8a5935a9a58ddfcbf75e0f88139d7f4b))
* **dfm:** expose JLCPCB 2-layer PTH annular process limits without false acceptance ([#1434](https://github.com/oaslananka/kicad-mcp-pro/issues/1434)) ([63c2796](https://github.com/oaslananka/kicad-mcp-pro/commit/63c2796b4e1b913029765d1ba1a1e048f410d31d))
* **dfm:** flag undersized circular PTH lands without fabrication approval ([#1435](https://github.com/oaslananka/kicad-mcp-pro/issues/1435)) ([ef95caa](https://github.com/oaslananka/kicad-mcp-pro/commit/ef95caaab17515b5e06a2792ba427ead2a2398b3))
* **eval:** isolate reviewed Ops benchmark hosts from ambient KiCad GUI IPC ([#1404](https://github.com/oaslananka/kicad-mcp-pro/issues/1404)) ([9faeda1](https://github.com/oaslananka/kicad-mcp-pro/commit/9faeda1978408bf09d12916108cccdcc7adf338a))
* **evals:** eliminate new Sonar findings in Ops audit reconciliation ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1357](https://github.com/oaslananka/kicad-mcp-pro/issues/1357)) ([178bf47](https://github.com/oaslananka/kicad-mcp-pro/commit/178bf4794f5e0556e6329e2d29a5ca8d56458f35))
* **evals:** prevent path traversal when loading reviewed Ops traces ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1354](https://github.com/oaslananka/kicad-mcp-pro/issues/1354)) ([40e50b7](https://github.com/oaslananka/kicad-mcp-pro/commit/40e50b7f4f3ebbe1b0e778be4de405f1468ae1c6))
* **evals:** reject mismatched gateway and MCP tool outcomes ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([#1359](https://github.com/oaslananka/kicad-mcp-pro/issues/1359)) ([92295fa](https://github.com/oaslananka/kicad-mcp-pro/commit/92295fadbaa9619dece7baafa68fa4174b9c1b6a))
* **eval:** verify live KiCad PCB readiness before GUI phase ([#1214](https://github.com/oaslananka/kicad-mcp-pro/issues/1214)) ([00b0d1a](https://github.com/oaslananka/kicad-mcp-pro/commit/00b0d1ae1e4eff4f5f02ea540fc86e669885f1ef))
* **ipc:** refresh native transaction service after project reset ([#1339](https://github.com/oaslananka/kicad-mcp-pro/issues/1339)) ([#1340](https://github.com/oaslananka/kicad-mcp-pro/issues/1340)) ([3224d8d](https://github.com/oaslananka/kicad-mcp-pro/commit/3224d8d271a6afeea9932899a9650f90cff3fa9b))
* **mechanical:** enforce declared connector datum tolerance budgets ([#1433](https://github.com/oaslananka/kicad-mcp-pro/issues/1433)) ([fdebb8e](https://github.com/oaslananka/kicad-mcp-pro/commit/fdebb8e6a24a04c975e591a72d48a9e38a407cb1))
* **pcb:** accept KiCad 10 missing-ID deletion postcondition ([#1275](https://github.com/oaslananka/kicad-mcp-pro/issues/1275)) ([47056e4](https://github.com/oaslananka/kicad-mcp-pro/commit/47056e46eab4c9cea9afa5de5d4b8d1fd87f5afe))
* **pcb:** distinguish stale IPC from board-design failures ([#1401](https://github.com/oaslananka/kicad-mcp-pro/issues/1401)) ([43ae9c8](https://github.com/oaslananka/kicad-mcp-pro/commit/43ae9c82caf1516781886083bafb833a29ecbfe2))
* **pcb:** keep NPTH mounting-hole pads copper-free ([#1324](https://github.com/oaslananka/kicad-mcp-pro/issues/1324)) ([b3d4e95](https://github.com/oaslananka/kicad-mcp-pro/commit/b3d4e95f791b6b4e09f40c0d818d971e33aabba8))
* **pcb:** make outline retries idempotent and test XL4015 nets ([#1330](https://github.com/oaslananka/kicad-mcp-pro/issues/1330)) ([92d5ba9](https://github.com/oaslananka/kicad-mcp-pro/commit/92d5ba9da31b86bb361427c9f6cb45f05ae59974))
* **pcb:** normalize schematic Datasheet placeholder in PCB sync ([#1328](https://github.com/oaslananka/kicad-mcp-pro/issues/1328)) ([4ec5eec](https://github.com/oaslananka/kicad-mcp-pro/commit/4ec5eec3d615a2280796df1fe3c4d47e4b539852))
* **pcb:** preserve footprint 3D models when moving and rotating ([#1325](https://github.com/oaslananka/kicad-mcp-pro/issues/1325)) ([3659ceb](https://github.com/oaslananka/kicad-mcp-pro/commit/3659ceb5e7ee9c7ef73e53cc0cad2ca70bbd5dde))
* **pcb:** preserve schematic footprint identity fields and angles ([#1326](https://github.com/oaslananka/kicad-mcp-pro/issues/1326)) ([714ebb5](https://github.com/oaslananka/kicad-mcp-pro/commit/714ebb5e40e7161052cba38539fbaf4193b36226))
* **placement:** evaluate rotated courtyard bounds and connector overhang ([#1383](https://github.com/oaslananka/kicad-mcp-pro/issues/1383)) ([10159d6](https://github.com/oaslananka/kicad-mcp-pro/commit/10159d673af1f6bce5f3c2ec6ad249ae452e3f6a))
* **qa:** make benchmark results and Advanced QA evidence trustworthy ([#1377](https://github.com/oaslananka/kicad-mcp-pro/issues/1377)) ([0c1b370](https://github.com/oaslananka/kicad-mcp-pro/commit/0c1b370e19fb9c81379448c104f5c517105c8424))
* **quality-gate:** measure actual supply-pad proximity before reporting decoupling findings ([#1416](https://github.com/oaslananka/kicad-mcp-pro/issues/1416)) ([c074717](https://github.com/oaslananka/kicad-mcp-pro/commit/c07471749b1c9e3fa17052e89c0137e6f7940a31))
* **quality:** preserve ASCII boundaries in release audit regexes ([#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)) ([#1438](https://github.com/oaslananka/kicad-mcp-pro/issues/1438)) ([2c93e4b](https://github.com/oaslananka/kicad-mcp-pro/commit/2c93e4b0d6aaa4986321a2de20a9e452fae42a5f))
* **quality:** reduce cognitive complexity in scripts and domain utility helpers ([#1300](https://github.com/oaslananka/kicad-mcp-pro/issues/1300)) ([bd55d0d](https://github.com/oaslananka/kicad-mcp-pro/commit/bd55d0d7710ae2901593f2eec064170b8d4e8d88))
* **quality:** resolve 53 sonar code smells across core, tools, and scripts ([#1296](https://github.com/oaslananka/kicad-mcp-pro/issues/1296)) ([66b5884](https://github.com/oaslananka/kicad-mcp-pro/commit/66b5884e1de9516d05607c696992101280e5ab6e))
* **quality:** resolve idioms, regex simplifications, and cleanups ([#1299](https://github.com/oaslananka/kicad-mcp-pro/issues/1299)) ([fece559](https://github.com/oaslananka/kicad-mcp-pro/commit/fece5599b153886a7bb24f5a1a5a652faa29bb1d))
* **quality:** resolve production code smells and nested conditionals ([#1297](https://github.com/oaslananka/kicad-mcp-pro/issues/1297)) ([42fd070](https://github.com/oaslananka/kicad-mcp-pro/commit/42fd070e565fb98f06dfb4de5977cd72627510e9))
* **quality:** resolve Sonar code smells and reliability findings (pack 9) ([#1332](https://github.com/oaslananka/kicad-mcp-pro/issues/1332)) ([8362e9c](https://github.com/oaslananka/kicad-mcp-pro/commit/8362e9cb4548f0a7b4da9759da7837b4a32a46e5)), closes [#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)
* **release:** evaluate publish gate after intentionally skipped jobs ([#1227](https://github.com/oaslananka/kicad-mcp-pro/issues/1227)) ([30021b7](https://github.com/oaslananka/kicad-mcp-pro/commit/30021b7eea5f77f84b625137371403cef29cc5d7))
* **routing:** reject partial SES imports and unsupported KiCad 10 nets ([b807467](https://github.com/oaslananka/kicad-mcp-pro/commit/b807467ca8b9414095f866e2e759acae6c7faeef))
* **schematic:** fail closed on unsafe wire routing ([#1364](https://github.com/oaslananka/kicad-mcp-pro/issues/1364)) ([#1365](https://github.com/oaslananka/kicad-mcp-pro/issues/1365)) ([fc9206c](https://github.com/oaslananka/kicad-mcp-pro/commit/fc9206c4033cedb0e694b31d0e388e221c058ae3))
* **schematic:** keep quoted wire literals from becoming electrical connections ([#1408](https://github.com/oaslananka/kicad-mcp-pro/issues/1408)) ([04ff246](https://github.com/oaslananka/kicad-mcp-pro/commit/04ff24634ceb3df8ee1c55cafc3765cb6dc897a6))
* **schematic:** preserve inherited symbol properties for native KiCad ERC ([#1366](https://github.com/oaslananka/kicad-mcp-pro/issues/1366)) ([#1367](https://github.com/oaslananka/kicad-mcp-pro/issues/1367)) ([ca87793](https://github.com/oaslananka/kicad-mcp-pro/commit/ca8779385ecd8ae4589e1215ce60020ecd4c273c))
* **schematic:** preserve multi-unit pin netlist connectivity ([#1329](https://github.com/oaslananka/kicad-mcp-pro/issues/1329)) ([020db08](https://github.com/oaslananka/kicad-mcp-pro/commit/020db089d49d01579804aead46b5e9925e63d218))
* **schematic:** prevent kicad-sch-api round-trip data loss ([#1411](https://github.com/oaslananka/kicad-mcp-pro/issues/1411)) ([70fb4e8](https://github.com/oaslananka/kicad-mcp-pro/commit/70fb4e80fa2501cbdc69215fbc0e9a8c8e7d7b5d))
* **schematic:** refuse unsafe foreign-net merges before route commit ([#1415](https://github.com/oaslananka/kicad-mcp-pro/issues/1415)) ([ed0fa76](https://github.com/oaslananka/kicad-mcp-pro/commit/ed0fa76a98bb9c64fb5151a213481da5851c38aa))
* **security:** patch Hono static middleware bypass advisory ([#1373](https://github.com/oaslananka/kicad-mcp-pro/issues/1373)) ([d12e91f](https://github.com/oaslananka/kicad-mcp-pro/commit/d12e91f1a4fc83c1bd5f1b64d2a27bcded66e7d2))
* **security:** patch Tokio RustSec-2026-0386 in Tauri lockfile ([#1439](https://github.com/oaslananka/kicad-mcp-pro/issues/1439)) ([38d086e](https://github.com/oaslananka/kicad-mcp-pro/commit/38d086eca91f85e430c0415932a967118142151f))
* **skills:** reject symlinked mirror paths before writes ([#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)) ([#1255](https://github.com/oaslananka/kicad-mcp-pro/issues/1255)) ([b02d064](https://github.com/oaslananka/kicad-mcp-pro/commit/b02d0649815a3d6a0accb12bd632cde9ed5d5641))
* **sonar:** address 24 regex and reliability findings ([#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)) ([#1286](https://github.com/oaslananka/kicad-mcp-pro/issues/1286)) ([ed4d1b1](https://github.com/oaslananka/kicad-mcp-pro/commit/ed4d1b1506458cf6540b29fd2976621f37bfd3d1))
* **sonar:** avoid new review findings in batch ([#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)) ([#1287](https://github.com/oaslananka/kicad-mcp-pro/issues/1287)) ([9f8e7f1](https://github.com/oaslananka/kicad-mcp-pro/commit/9f8e7f1dc7faaa8895a98dfd5c42a4911cbf3a7b))
* **sonar:** remove signed witness smells and gate new PR issues ([#1391](https://github.com/oaslananka/kicad-mcp-pro/issues/1391)) ([3d0fa2e](https://github.com/oaslananka/kicad-mcp-pro/commit/3d0fa2e0c2522c977a49c0009aa48f49fc165423))
* **sonar:** resolve final five regex performance findings ([#854](https://github.com/oaslananka/kicad-mcp-pro/issues/854)) ([#1288](https://github.com/oaslananka/kicad-mcp-pro/issues/1288)) ([1179ea6](https://github.com/oaslananka/kicad-mcp-pro/commit/1179ea6617c992bf0df1a020dd85a6a3037cf60d))
* **sonar:** secure dependency snapshot and remove low-risk findings ([#1414](https://github.com/oaslananka/kicad-mcp-pro/issues/1414)) ([3140d8a](https://github.com/oaslananka/kicad-mcp-pro/commit/3140d8a54487bd6d925a2cd1c33a8d0005518fcf))
* **telemetry:** simplify secret-field redaction pattern ([#1312](https://github.com/oaslananka/kicad-mcp-pro/issues/1312)) ([6da4fed](https://github.com/oaslananka/kicad-mcp-pro/commit/6da4fed0f5452a8cfb9e0f9e0738e5eb0d102a6b))
* **test:** baseline normalized KiCad 10.0.7 BOM projects ([#1323](https://github.com/oaslananka/kicad-mcp-pro/issues/1323)) ([e6f2fb8](https://github.com/oaslananka/kicad-mcp-pro/commit/e6f2fb82dd4d4b4e47ca066537a4e46b0d53f5ed))
* **tests:** follow pinned Express 5 updates in app policy ([#1361](https://github.com/oaslananka/kicad-mcp-pro/issues/1361)) ([f615487](https://github.com/oaslananka/kicad-mcp-pro/commit/f615487b6eabfed7640205f069daf157a5f4a205))
* **tests:** resolve composite assertions and narrow pytest raises blocks ([#1298](https://github.com/oaslananka/kicad-mcp-pro/issues/1298)) ([aa57335](https://github.com/oaslananka/kicad-mcp-pro/commit/aa5733559d3581da6fec1f5a240c8cb77d8e0fc9))
* **types:** resolve unbound variables, dead code, and optional dependency fallbacks ([#1309](https://github.com/oaslananka/kicad-mcp-pro/issues/1309)) ([caedd40](https://github.com/oaslananka/kicad-mcp-pro/commit/caedd40317d0f244729c7e488fd0b6ea172d8de4))
* **validation:** compare footprint parity against selected saved PCB ([#1430](https://github.com/oaslananka/kicad-mcp-pro/issues/1430)) ([3978af8](https://github.com/oaslananka/kicad-mcp-pro/commit/3978af8710ca1b117f0a037f103d873ef5ab6564))
* **validation:** normalize NC net escapes on both sides ([#1384](https://github.com/oaslananka/kicad-mcp-pro/issues/1384)) ([0e1eeab](https://github.com/oaslananka/kicad-mcp-pro/commit/0e1eeab6b1da7ff41cf3acb234a4f04a7b46d855))
* **validation:** recognize KiCad-generated NC pad names in PCB transfer gate ([#1379](https://github.com/oaslananka/kicad-mcp-pro/issues/1379)) ([d798aa3](https://github.com/oaslananka/kicad-mcp-pro/commit/d798aa3383d1a175ffbee278d2fb95f69b98d231))
* **validation:** recognize USB VBUS rail and NC pin semantics ([#1382](https://github.com/oaslananka/kicad-mcp-pro/issues/1382)) ([8f954a3](https://github.com/oaslananka/kicad-mcp-pro/commit/8f954a31663109eef4eb2d435de2efb7cfc9286a))


### Documentation

* **compat:** audit KiCad 10.0.7 patch parity and Jammy exception ([#1235](https://github.com/oaslananka/kicad-mcp-pro/issues/1235)) ([dd6b50e](https://github.com/oaslananka/kicad-mcp-pro/commit/dd6b50ea0ba3ef13e4d085cb02ea071edc77f339))
* **compat:** record exact-main 10.0.7 native and GUI qualification ([#1232](https://github.com/oaslananka/kicad-mcp-pro/issues/1232)) ([7cb3240](https://github.com/oaslananka/kicad-mcp-pro/commit/7cb32400d4fa65ea4dd744faf84f1748ab2e9b57))
* **compat:** record exact-main KiCad 10.0.7 platform evidence ([#1431](https://github.com/oaslananka/kicad-mcp-pro/issues/1431)) ([b2c51ad](https://github.com/oaslananka/kicad-mcp-pro/commit/b2c51adf00117c37ecef03af550bc9b135dbaf33))
* reference independent JLCPCB KiCad MCP Pro case study ([#1315](https://github.com/oaslananka/kicad-mcp-pro/issues/1315)) ([97fc067](https://github.com/oaslananka/kicad-mcp-pro/commit/97fc06796ad0ced427ee594a9dfef4f898741298))
* **skills:** fix gallery link across mirrored host skills ([#1295](https://github.com/oaslananka/kicad-mcp-pro/issues/1295)) ([e530e28](https://github.com/oaslananka/kicad-mcp-pro/commit/e530e28d0c348725c9b87c378d58bd222e58498a))

## [4.3.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.2.0...mcp-server-v4.3.0) (2026-10-11)


### Features

* **agents:** pilot Gemini extension and evidence-scoped host checks ([#1218](https://github.com/oaslananka/kicad-mcp-pro/issues/1218)) ([7daa4d3](https://github.com/oaslananka/kicad-mcp-pro/commit/7daa4d3e475cb66713001ffd44e4b74deef8fbbc))


### Bug Fixes

* **agents:** one canonical KiCad skill source and consistent client setup ([#1217](https://github.com/oaslananka/kicad-mcp-pro/issues/1217)) ([ab84ff3](https://github.com/oaslananka/kicad-mcp-pro/commit/ab84ff35454da91f4bc3ffe781ddc63d12030384))
* **agents:** safely delegate legacy installer to canonical Python setup ([#1223](https://github.com/oaslananka/kicad-mcp-pro/issues/1223)) ([0fedbc8](https://github.com/oaslananka/kicad-mcp-pro/commit/0fedbc858dafe6e299ca516ece223ea698af5bd2))
* **metadata:** generate npm publication docs from canonical metadata ([#1216](https://github.com/oaslananka/kicad-mcp-pro/issues/1216)) ([52602f6](https://github.com/oaslananka/kicad-mcp-pro/commit/52602f6c52d33235944e6b79ef2e2cc77f786c4a))
* **release:** auto-publish reviewed release after trusted green main CI ([#1215](https://github.com/oaslananka/kicad-mcp-pro/issues/1215)) ([03107fc](https://github.com/oaslananka/kicad-mcp-pro/commit/03107fc75e6b7dd2b32733c8e955df5f344069e8))


### Documentation

* **agents:** distinguish historical host tests from current qualification ([#1224](https://github.com/oaslananka/kicad-mcp-pro/issues/1224)) ([ad3bb67](https://github.com/oaslananka/kicad-mcp-pro/commit/ad3bb6780ece2d4e700674719a253c369f1f06b7))

## [4.2.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.1.0...mcp-server-v4.2.0) (2026-10-10)


### Features

* **evals:** report incomplete real-board corpus versions fail closed ([#1174](https://github.com/oaslananka/kicad-mcp-pro/issues/1174)) ([f54500c](https://github.com/oaslananka/kicad-mcp-pro/commit/f54500cf920f716897d55221e2b6f3976b92f379))


### Bug Fixes

* **ir:** reject incomplete hierarchical graph sidecars ([#1169](https://github.com/oaslananka/kicad-mcp-pro/issues/1169)) ([121b7ec](https://github.com/oaslananka/kicad-mcp-pro/commit/121b7ece2b089ef035316a95f279c354b523df41))
* **ir:** reject undeclared native child sheets before caching root-only graph ([#1172](https://github.com/oaslananka/kicad-mcp-pro/issues/1172)) ([5ab270f](https://github.com/oaslananka/kicad-mcp-pro/commit/5ab270f812764260f0fe2e1c287cc7fa83d8666f))
* **library:** require human-review state for conflicting facts ([#1177](https://github.com/oaslananka/kicad-mcp-pro/issues/1177)) ([3490648](https://github.com/oaslananka/kicad-mcp-pro/commit/3490648a64523a34c2569e964f9f022be5f8c1b7))
* **providers:** reject ambiguous numeric host declarations ([#1176](https://github.com/oaslananka/kicad-mcp-pro/issues/1176)) ([ee11ab2](https://github.com/oaslananka/kicad-mcp-pro/commit/ee11ab2276aed6364dc4bea92c18e76fd0f0ff12))
* **providers:** reject non-Boolean readiness responses ([#1175](https://github.com/oaslananka/kicad-mcp-pro/issues/1175)) ([c70d18a](https://github.com/oaslananka/kicad-mcp-pro/commit/c70d18ae8377f19caeed38f261a83324847ea5eb))
* **providers:** revalidate request manifest and evidence boundaries ([#1182](https://github.com/oaslananka/kicad-mcp-pro/issues/1182)) ([c93559e](https://github.com/oaslananka/kicad-mcp-pro/commit/c93559e47fc9dba2e0bdc11f64467f1ad1d0d6c1))
* **providers:** revalidate returned SDK model instances ([#1178](https://github.com/oaslananka/kicad-mcp-pro/issues/1178)) ([e8be26a](https://github.com/oaslananka/kicad-mcp-pro/commit/e8be26a5f79521173830be95c25d7b97cbf759ec))
* **providers:** validate exact network host declarations ([#1173](https://github.com/oaslananka/kicad-mcp-pro/issues/1173)) ([6e8b815](https://github.com/oaslananka/kicad-mcp-pro/commit/6e8b815aec3530d44f9718a70ac0eb72e61ae248))


### Documentation

* distinguish verified KiCad baseline and archived audit steps ([#1170](https://github.com/oaslananka/kicad-mcp-pro/issues/1170)) ([8f6a631](https://github.com/oaslananka/kicad-mcp-pro/commit/8f6a631d01cfb64fad91ba8b2707eaf4eec6741f))
* **ir:** align incremental state pilot example with single-sheet guard ([#1171](https://github.com/oaslananka/kicad-mcp-pro/issues/1171)) ([44608f5](https://github.com/oaslananka/kicad-mcp-pro/commit/44608f552fe5b441705c79f03c636360a3845fad))
* **kicad:** preserve native 10.0.7 Linux canary evidence ([#1183](https://github.com/oaslananka/kicad-mcp-pro/issues/1183)) ([6db1b36](https://github.com/oaslananka/kicad-mcp-pro/commit/6db1b36875e30aaf97b49ab87fd30e43253a100f))
* **kicad:** retain signed Windows 10.0.7 native CLI evidence ([#1189](https://github.com/oaslananka/kicad-mcp-pro/issues/1189)) ([52b8b0b](https://github.com/oaslananka/kicad-mcp-pro/commit/52b8b0b5ada6e36ef809978105c119d82b23305b))
* **release:** align manual publishing and maintenance paths ([#1180](https://github.com/oaslananka/kicad-mcp-pro/issues/1180)) ([f3522df](https://github.com/oaslananka/kicad-mcp-pro/commit/f3522dfc822811286c31860e70ee66acd47ac76e))

## [4.1.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.0.2...mcp-server-v4.1.0) (2026-10-09)


### Features

* **library:** version cited component evidence drafts ([#946](https://github.com/oaslananka/kicad-mcp-pro/issues/946)) ([#1157](https://github.com/oaslananka/kicad-mcp-pro/issues/1157)) ([ba0c61d](https://github.com/oaslananka/kicad-mcp-pro/commit/ba0c61d1905b1f94012fdb36d63b1d090294aad0))
* **project:** opt-in persistent incremental graph-state pilot ([#944](https://github.com/oaslananka/kicad-mcp-pro/issues/944)) ([#1137](https://github.com/oaslananka/kicad-mcp-pro/issues/1137)) ([8bef093](https://github.com/oaslananka/kicad-mcp-pro/commit/8bef093c9c242901dc6a5f4b1d49bf68100fc4e7))
* **providers:** experimental Provider SDK v0 contracts and guarded execution ([#1135](https://github.com/oaslananka/kicad-mcp-pro/issues/1135)) ([be3f415](https://github.com/oaslananka/kicad-mcp-pro/commit/be3f415f5cd56cf081450017b4c3499684810c0e))


### Bug Fixes

* **ci:** handle read-only ruleset bypass visibility in audit ([#1154](https://github.com/oaslananka/kicad-mcp-pro/issues/1154)) ([907b1e8](https://github.com/oaslananka/kicad-mcp-pro/commit/907b1e8de954c2251cde71c61df5ca79bf63af3b))
* **deps:** update CairoSVG to patched 2.9.1 ([#1155](https://github.com/oaslananka/kicad-mcp-pro/issues/1155)) ([53ca380](https://github.com/oaslananka/kicad-mcp-pro/commit/53ca380ce07fbcf3067e2479c0411921a8fab9a7))
* **eval:** reject contradictory infrastructure exclusions in outcome KPIs ([#729](https://github.com/oaslananka/kicad-mcp-pro/issues/729)) ([#1144](https://github.com/oaslananka/kicad-mcp-pro/issues/1144)) ([3a78a47](https://github.com/oaslananka/kicad-mcp-pro/commit/3a78a4757c20ec93c373bfd0a650e2fb8270aad4))
* **eval:** reject loose unindexed reference-attempt evidence ([#730](https://github.com/oaslananka/kicad-mcp-pro/issues/730)) ([#1143](https://github.com/oaslananka/kicad-mcp-pro/issues/1143)) ([d923c31](https://github.com/oaslananka/kicad-mcp-pro/commit/d923c3193817843ef86418b605c95bd334a2ed1e))
* **evals:** prevent infrastructure-invalid attempts hiding executed PCB work ([#730](https://github.com/oaslananka/kicad-mcp-pro/issues/730)) ([#1139](https://github.com/oaslananka/kicad-mcp-pro/issues/1139)) ([2cd28fc](https://github.com/oaslananka/kicad-mcp-pro/commit/2cd28fc8e24e070f2142b596afa20ce0c62ccb56))
* **gui:** one functional Windows tray, supported KiCad discovery and readable health UI ([#1138](https://github.com/oaslananka/kicad-mcp-pro/issues/1138)) ([95145db](https://github.com/oaslananka/kicad-mcp-pro/commit/95145dbe628e74e6553242c7b540ebcc6ed1eaf0))
* **http:** enforce MCP request limit before body buffering ([#1162](https://github.com/oaslananka/kicad-mcp-pro/issues/1162)) ([d885eb9](https://github.com/oaslananka/kicad-mcp-pro/commit/d885eb983bf81cba9ea290d6bb565102cd9964cd))
* **http:** honor configured MCP session capacity in contract shim ([#1165](https://github.com/oaslananka/kicad-mcp-pro/issues/1165)) ([962456f](https://github.com/oaslananka/kicad-mcp-pro/commit/962456fa5df153f6cb26cbfa3acc8e1d553495ed))
* **pcb:** prevent lost edits in concurrent file-backed mutations ([#1161](https://github.com/oaslananka/kicad-mcp-pro/issues/1161)) ([cda8afc](https://github.com/oaslananka/kicad-mcp-pro/commit/cda8afca6a313029914570cf598a9f114e5cacaa))
* **providers:** reject incomplete async adapters before registration ([#1156](https://github.com/oaslananka/kicad-mcp-pro/issues/1156)) ([9ae530b](https://github.com/oaslananka/kicad-mcp-pro/commit/9ae530b96a5aad6ba9b67ec377cdf428bef02ff6))
* **schematic:** preserve visual review state across interrupted writes ([#1164](https://github.com/oaslananka/kicad-mcp-pro/issues/1164)) ([8b12a16](https://github.com/oaslananka/kicad-mcp-pro/commit/8b12a1684884c1f8ee8c3a82d702722d04aa9d6f))
* **security:** confine native audit CLI files to trusted scratch cwd ([#1151](https://github.com/oaslananka/kicad-mcp-pro/issues/1151)) ([8ce94ae](https://github.com/oaslananka/kicad-mcp-pro/commit/8ce94aee421393b856edece55ab7f99b9887ac4c))
* **security:** restrict runtime drift report writes to local workspace ([#1152](https://github.com/oaslananka/kicad-mcp-pro/issues/1152)) ([3fdb748](https://github.com/oaslananka/kicad-mcp-pro/commit/3fdb74849611f68f9bcc00e6875134eadfffaf5b))


### Performance Improvements

* **sexpr:** avoid quadratic suffix copies in cursor scanners ([#1163](https://github.com/oaslananka/kicad-mcp-pro/issues/1163)) ([e70d152](https://github.com/oaslananka/kicad-mcp-pro/commit/e70d15240c4ab9d943349d9093f6c6b3b4c4e2e7))


### Documentation

* **security:** scope active KiCad projects to one server process ([#1166](https://github.com/oaslananka/kicad-mcp-pro/issues/1166)) ([4260a21](https://github.com/oaslananka/kicad-mcp-pro/commit/4260a21834d04b7319b3e8e104665e01441bf764))

## [4.0.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.0.1...mcp-server-v4.0.2) (2026-10-07)


### Bug Fixes

* **ci:** keep release contracts version-agnostic ([#1111](https://github.com/oaslananka/kicad-mcp-pro/issues/1111)) ([2f1770d](https://github.com/oaslananka/kicad-mcp-pro/commit/2f1770d7ea7ad7978db8a84ec98d7556cce91469))
* **deps:** repair post-upgrade policy contracts ([#1117](https://github.com/oaslananka/kicad-mcp-pro/issues/1117)) ([0c29305](https://github.com/oaslananka/kicad-mcp-pro/commit/0c29305ac0489b81ef9f703b531a521005eeeff1))


### Documentation

* correct canonical OpenSSF badge project ([#1133](https://github.com/oaslananka/kicad-mcp-pro/issues/1133)) ([99abf95](https://github.com/oaslananka/kicad-mcp-pro/commit/99abf9584186d3c908b075a2556b9027bb031bf4))
* **release:** align publish environment approval policy ([#1110](https://github.com/oaslananka/kicad-mcp-pro/issues/1110)) ([0235f87](https://github.com/oaslananka/kicad-mcp-pro/commit/0235f87cd5f82ee0e8519a758e7f9bfa7acdaa33))

## [4.0.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v4.0.0...mcp-server-v4.0.1) (2026-10-06)


### Bug Fixes

* **ci:** gate repository tooling contracts ([#1107](https://github.com/oaslananka/kicad-mcp-pro/issues/1107)) ([6791971](https://github.com/oaslananka/kicad-mcp-pro/commit/6791971a64296493fb0907eb898e446c2b9a4d70))
* **ci:** restore post-merge test contracts ([#1093](https://github.com/oaslananka/kicad-mcp-pro/issues/1093)) ([4aefe1a](https://github.com/oaslananka/kicad-mcp-pro/commit/4aefe1aa1387a58d0fff34a354a1de83f52021c3))
* **deps:** update multidict to 6.9.1 ([#1105](https://github.com/oaslananka/kicad-mcp-pro/issues/1105)) ([3178f15](https://github.com/oaslananka/kicad-mcp-pro/commit/3178f1590fe17d783a181c2b1d5c94e39fb5a904))
* **manufacturing:** harden release-evidence semantics ([#1091](https://github.com/oaslananka/kicad-mcp-pro/issues/1091)) ([9354b0e](https://github.com/oaslananka/kicad-mcp-pro/commit/9354b0eecc25a100623863168fc5738f00d7ac5d))
* **release:** bind protocol schema publish to release tag ([#1083](https://github.com/oaslananka/kicad-mcp-pro/issues/1083)) ([b0186cf](https://github.com/oaslananka/kicad-mcp-pro/commit/b0186cfbf0453af48ad95b48dfa3806ecfb76ceb))
* **routing:** escape net-class rule expressions ([#1089](https://github.com/oaslananka/kicad-mcp-pro/issues/1089)) ([af66e4f](https://github.com/oaslananka/kicad-mcp-pro/commit/af66e4f8cc7b2d9c8b1840ed00da6df5c1533ad0))
* **routing:** reject wildcard time-domain groups ([#1090](https://github.com/oaslananka/kicad-mcp-pro/issues/1090)) ([82050e0](https://github.com/oaslananka/kicad-mcp-pro/commit/82050e0961b2868c34f9d251ac33096e7870b93e))

## [4.0.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.37.0...mcp-server-v4.0.0) (2026-10-05)


### ⚠ BREAKING CHANGES

* **protocol-schemas:** tool-effect-manifest now requires schema major 2 and the protocol-schemas package must release on the 2.x line.

### Features

* **contracts:** emit argument shape facts ([ce71693](https://github.com/oaslananka/kicad-mcp-pro/commit/ce716931c13fdc27411b9c035e9759b86439451b))
* **contracts:** expose reviewed argument breadth facts ([28e6112](https://github.com/oaslananka/kicad-mcp-pro/commit/28e6112eff4f8e1f1c4fda73beb252207f48e76d))
* **contracts:** model reviewed argument shape facts ([659f299](https://github.com/oaslananka/kicad-mcp-pro/commit/659f29979770a0883a7d5e81d00535dde447756b))
* **protocol-schemas:** document tool-effect manifest v2 ([9ab85d5](https://github.com/oaslananka/kicad-mcp-pro/commit/9ab85d57f7f968281843eab98f17310c404eaa2d))
* **schemas:** define tool effect manifest v2 argument shapes ([a743c5d](https://github.com/oaslananka/kicad-mcp-pro/commit/a743c5d554fc153f84f6bd783fae8f52654b7025))
* **schemas:** type argument shape facts ([1d14bd9](https://github.com/oaslananka/kicad-mcp-pro/commit/1d14bd91ad5deabb94f0535f455a90525685b325))


### Bug Fixes

* **manufacturing:** harden panelization runner analysis ([170c757](https://github.com/oaslananka/kicad-mcp-pro/commit/170c7571bf36f0b32d2cfc57724fc53228d5228a))
* **manufacturing:** restore real newlines in CPL test ([904d273](https://github.com/oaslananka/kicad-mcp-pro/commit/904d2732c96a50b2bde8b1884e2bc83d84ce67f9))
* **protocol-schemas:** prioritize unsupported major errors ([f23ca72](https://github.com/oaslananka/kicad-mcp-pro/commit/f23ca72241668f5c99e69d14c183838786aa64cf))


### Documentation

* add hierarchical agent instructions ([#1071](https://github.com/oaslananka/kicad-mcp-pro/issues/1071)) ([b64b960](https://github.com/oaslananka/kicad-mcp-pro/commit/b64b96067e11e02a2a43fe6e88c5569394ba2558))

## [3.37.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.36.0...mcp-server-v3.37.0) (2026-10-02)


### Features

* **mcp:** promote public protocol contract ([#1039](https://github.com/oaslananka/kicad-mcp-pro/issues/1039)) ([a1fdaad](https://github.com/oaslananka/kicad-mcp-pro/commit/a1fdaadf481a63c33371e8002f78b35ce166d12f))

## [3.36.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.35.2...mcp-server-v3.36.0) (2026-10-02)


### Features

* **contracts:** publish reviewed tool effect manifest ([#1014](https://github.com/oaslananka/kicad-mcp-pro/issues/1014)) ([e5065df](https://github.com/oaslananka/kicad-mcp-pro/commit/e5065df453a57367cf1ea83437717967d36de77c))
* **evidence:** add append-only release approval audit history ([#1017](https://github.com/oaslananka/kicad-mcp-pro/issues/1017)) ([dd8d24e](https://github.com/oaslananka/kicad-mcp-pro/commit/dd8d24e2c62944aa20dd29e0673c17f93fb6cc0f))
* **evidence:** add fail-closed release evidence policy ([#1006](https://github.com/oaslananka/kicad-mcp-pro/issues/1006)) ([e460e28](https://github.com/oaslananka/kicad-mcp-pro/commit/e460e28a4dd0f2c105a1d2db3e26eb731769c543))
* **evidence:** bridge freshness into edit-impact service ([#1004](https://github.com/oaslananka/kicad-mcp-pro/issues/1004)) ([8ea72be](https://github.com/oaslananka/kicad-mcp-pro/commit/8ea72bef5d39da67bf6c8e5c22a3cce9100c8750))
* **evidence:** deterministic evidence freshness v1 core ([#1002](https://github.com/oaslananka/kicad-mcp-pro/issues/1002)) ([ccc9539](https://github.com/oaslananka/kicad-mcp-pro/commit/ccc9539f71a742473260853a9aa59bfd3a053a7d))
* **evidence:** hard-gate runtime release decisions on stale proof ([#1007](https://github.com/oaslananka/kicad-mcp-pro/issues/1007)) ([7dff3f5](https://github.com/oaslananka/kicad-mcp-pro/commit/7dff3f578901d1c9542145d6c58a5144cc63db80))
* **intent:** HardwareIntentContract v1 with conservative design-spec adapter ([#1001](https://github.com/oaslananka/kicad-mcp-pro/issues/1001)) ([cc61a6f](https://github.com/oaslananka/kicad-mcp-pro/commit/cc61a6f3e2eae038d44dc3828347b52079b5088f))
* **ir:** add Engineering Graph v1 core ([#996](https://github.com/oaslananka/kicad-mcp-pro/issues/996)) ([dcbac0f](https://github.com/oaslananka/kicad-mcp-pro/commit/dcbac0fc43057914492482be48148bf30f02e093))
* **ir:** prove Engineering Graph round-trip and bounded incremental updates ([#1000](https://github.com/oaslananka/kicad-mcp-pro/issues/1000)) ([abf8ac2](https://github.com/oaslananka/kicad-mcp-pro/commit/abf8ac20ca3ce5a2b1364d897e0fbb440300f00d))
* **mcp:** migrate server to SDK v2 ([#1026](https://github.com/oaslananka/kicad-mcp-pro/issues/1026)) ([3ce3998](https://github.com/oaslananka/kicad-mcp-pro/commit/3ce39986dccd48beb36503f7f0b9664645c9f91d))
* **schematic:** route around drawn module boundaries and pin geometry ([81b61e5](https://github.com/oaslananka/kicad-mcp-pro/commit/81b61e5f55c6a45ff873e7f87c48c2410f31922a))


### Bug Fixes

* **deps:** remediate fast-uri and PyJWT security floors ([#997](https://github.com/oaslananka/kicad-mcp-pro/issues/997)) ([df6ff2b](https://github.com/oaslananka/kicad-mcp-pro/commit/df6ff2b72cc32e929b8542fcfa9527e73498d0d4))
* **release:** regenerate version-derived artifacts ([#1034](https://github.com/oaslananka/kicad-mcp-pro/issues/1034)) ([b7d6a87](https://github.com/oaslananka/kicad-mcp-pro/commit/b7d6a8700e8c041275c1f007bfee4cc1bda51ea5))
* **router:** enforce strict obstacle keepouts on all direct routes and enable hop-overs ([8ed649f](https://github.com/oaslananka/kicad-mcp-pro/commit/8ed649f3410545b12f8fb8287b07fbe7e486bf50))
* **router:** increase max_steps budget to support full-sheet A3 routing channels ([04b6b19](https://github.com/oaslananka/kicad-mcp-pro/commit/04b6b190121bf2d60d837b5d9aac08e159fc9fed))
* **router:** keep bundle-aware A* cost model consistent ([7a4e0d8](https://github.com/oaslananka/kicad-mcp-pro/commit/7a4e0d83ea9f198cc938864e7280ad642f3ff34e))
* **schematic:** align primitive bounds rotation with KiCad pin placement convention ([da6475a](https://github.com/oaslananka/kicad-mcp-pro/commit/da6475aab33d9060da6066d16b4523f203776ae1))
* **schematic:** drop a junction when the last wire ends up leaving it ([e4b6acb](https://github.com/oaslananka/kicad-mcp-pro/commit/e4b6acb91bcefcd1ab5693a33c7dd984ca4edf10))
* **schematic:** harden escape-and-route integration ([#1015](https://github.com/oaslananka/kicad-mcp-pro/issues/1015)) ([bb3f546](https://github.com/oaslananka/kicad-mcp-pro/commit/bb3f546e16a9810ba66e9294e9517c495ec5f41d))
* **schematic:** implement escape-and-route wiring with primitive-accurate bounding boxes ([800e8f4](https://github.com/oaslananka/kicad-mcp-pro/commit/800e8f4c1f2a8eed0c26c67081283f73a0d41853))
* **schematic:** include arc extrema in routing bounds ([67d4829](https://github.com/oaslananka/kicad-mcp-pro/commit/67d482956364ace9d22927eb0b0b6b194938dd6d))
* **schematic:** keep routed wires clear of other nets ([c45a3ac](https://github.com/oaslananka/kicad-mcp-pro/commit/c45a3ac167dc3196e3bce6a72906c5ebd39dd3e5))
* **schematic:** keep two-terminal pin labels horizontal ([#1028](https://github.com/oaslananka/kicad-mcp-pro/issues/1028)) ([ae79e29](https://github.com/oaslananka/kicad-mcp-pro/commit/ae79e2967136d8375a146ea7e6eb940a6884ed05))
* **schematic:** preserve sexpr regex semantics ([1a8d13e](https://github.com/oaslananka/kicad-mcp-pro/commit/1a8d13e6d980f46e391b3d5cb1eb009fb5e3715c))
* **schematic:** snap the escape stub onto the router's grid ([ee257e0](https://github.com/oaslananka/kicad-mcp-pro/commit/ee257e01bddc2a187fc96f705ece8dec6a9f18d3))
* **security:** raise urllib3 floor to 2.8.0 ([#1020](https://github.com/oaslananka/kicad-mcp-pro/issues/1020)) ([efa66f2](https://github.com/oaslananka/kicad-mcp-pro/commit/efa66f2c770db3c5111205364260b6521bb48784))
* **security:** update GitPython security floor ([#1023](https://github.com/oaslananka/kicad-mcp-pro/issues/1023)) ([2efa902](https://github.com/oaslananka/kicad-mcp-pro/commit/2efa902423df5cfdc72209d801ec9651488b0539))
* **security:** update PyJWT security floor ([#1022](https://github.com/oaslananka/kicad-mcp-pro/issues/1022)) ([9a5bc50](https://github.com/oaslananka/kicad-mcp-pro/commit/9a5bc508a077ea4b505d355cbb42cd20be12bfe9))
* **simulation:** make ngspice output paths portable ([#1024](https://github.com/oaslananka/kicad-mcp-pro/issues/1024)) ([cdbd3d7](https://github.com/oaslananka/kicad-mcp-pro/commit/cdbd3d747b826c6f6a2b55078615add207ba64a3))
* **tests:** stop two unit tests from asserting the developer's machine ([#978](https://github.com/oaslananka/kicad-mcp-pro/issues/978)) ([90bf3a7](https://github.com/oaslananka/kicad-mcp-pro/commit/90bf3a741108735a256741a2f432083247aef547))


### Performance Improvements

* **evidence:** avoid redundant audit chain rescan ([#1018](https://github.com/oaslananka/kicad-mcp-pro/issues/1018)) ([210e10a](https://github.com/oaslananka/kicad-mcp-pro/commit/210e10a054eb41b45ab1236bb1c302988f6c0f81))

## [3.35.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.35.1...mcp-server-v3.35.2) (2026-09-28)


### Bug Fixes

* **bom:** export reused hierarchical sheet instances ([#973](https://github.com/oaslananka/kicad-mcp-pro/issues/973)) ([f481e09](https://github.com/oaslananka/kicad-mcp-pro/commit/f481e096c25c0387606797de622fbd029b243fbe))
* **discovery:** prefer board and schematic matching the project stem ([#969](https://github.com/oaslananka/kicad-mcp-pro/issues/969)) ([1f3c13c](https://github.com/oaslananka/kicad-mcp-pro/commit/1f3c13ccd12618481b555bffd921c520fdc60fdb)), closes [#961](https://github.com/oaslananka/kicad-mcp-pro/issues/961)
* **export:** pass a file path to kicad-cli pos --output ([#966](https://github.com/oaslananka/kicad-mcp-pro/issues/966)) ([25da712](https://github.com/oaslananka/kicad-mcp-pro/commit/25da7127e2eec25747a4006748632c61cc1c6484)), closes [#957](https://github.com/oaslananka/kicad-mcp-pro/issues/957)
* **schematic:** detect power symbols by their lib_symbols power flag ([#967](https://github.com/oaslananka/kicad-mcp-pro/issues/967)) ([1cc46c4](https://github.com/oaslananka/kicad-mcp-pro/commit/1cc46c40621ee7f8f83975f67c662bd5800d513a)), closes [#959](https://github.com/oaslananka/kicad-mcp-pro/issues/959)
* **schematic:** fail closed on incomplete plan connectivity ([#974](https://github.com/oaslananka/kicad-mcp-pro/issues/974)) ([f00e065](https://github.com/oaslananka/kicad-mcp-pro/commit/f00e06525192303764ba7296fab40490383c98e8))
* **schematic:** preserve KiCad-authored wire segmentation ([#972](https://github.com/oaslananka/kicad-mcp-pro/issues/972)) ([f25db86](https://github.com/oaslananka/kicad-mcp-pro/commit/f25db866f1223fe38fec86a63d955b455f82f0ad))
* **schematic:** repair pin rotation PR validation ([#971](https://github.com/oaslananka/kicad-mcp-pro/issues/971)) ([1fb49df](https://github.com/oaslananka/kicad-mcp-pro/commit/1fb49dff9d47badf6194630de9411bf567b99a38))
* **schematic:** stop PWR_FLAG from naming and merging nets ([#968](https://github.com/oaslananka/kicad-mcp-pro/issues/968)) ([ec19c71](https://github.com/oaslananka/kicad-mcp-pro/commit/ec19c7167a3d7a75aa2ab92c3ee7aae24c19d3d2)), closes [#960](https://github.com/oaslananka/kicad-mcp-pro/issues/960)

## [3.35.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.35.0...mcp-server-v3.35.1) (2026-09-28)


### Bug Fixes

* **deps:** stagger automated dependency updates ([#955](https://github.com/oaslananka/kicad-mcp-pro/issues/955)) ([62c05f2](https://github.com/oaslananka/kicad-mcp-pro/commit/62c05f2dfaa834145d66e93feba0410d99935abd))

## [3.35.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.8...mcp-server-v3.35.0) (2026-09-24)


### Features

* add hardened OpenCode PR repair automation ([#921](https://github.com/oaslananka/kicad-mcp-pro/issues/921)) ([1d55c02](https://github.com/oaslananka/kicad-mcp-pro/commit/1d55c02e2f66c4a0bef7cd81aa7236427959500a))


### Bug Fixes

* defer transient live-model retries; keep active project on rejected apply_project ([#933](https://github.com/oaslananka/kicad-mcp-pro/issues/933)) ([79f07bf](https://github.com/oaslananka/kicad-mcp-pro/commit/79f07bfa0688f401c9e043d06e6fe672b184ba9f))
* **evals:** allow policy-defined single smoke config ([#929](https://github.com/oaslananka/kicad-mcp-pro/issues/929)) ([94a98f3](https://github.com/oaslananka/kicad-mcp-pro/commit/94a98f383fbc6e4fb281297ed92560f05151b08e))
* **evals:** guard read-only inspection selection ([#932](https://github.com/oaslananka/kicad-mcp-pro/issues/932)) ([0aad8e3](https://github.com/oaslananka/kicad-mcp-pro/commit/0aad8e32fad6721d499b25ca10065ed80d36da9c))
* **evals:** prevent Nemotron JSON truncation ([#930](https://github.com/oaslananka/kicad-mcp-pro/issues/930)) ([10fc22d](https://github.com/oaslananka/kicad-mcp-pro/commit/10fc22dc6606fce96943e9b6c4df6d82224bed69))
* **evals:** tolerate one retried-out live-model observation in the release gate ([#938](https://github.com/oaslananka/kicad-mcp-pro/issues/938)) ([8cd3f33](https://github.com/oaslananka/kicad-mcp-pro/commit/8cd3f333c680f2764eda853cc68001b3be2e6bc2))
* **evals:** tolerate shared NIM telemetry jitter ([#931](https://github.com/oaslananka/kicad-mcp-pro/issues/931)) ([12ab803](https://github.com/oaslananka/kicad-mcp-pro/commit/12ab8031f7aac6938b207e0df6aa9d23a044c169))
* harden OpenCode repair publishing permissions ([#923](https://github.com/oaslananka/kicad-mcp-pro/issues/923)) ([203c150](https://github.com/oaslananka/kicad-mcp-pro/commit/203c150254beb72a087f996cef4eac73728f5e70))
* **net:** call Track.length() instead of dividing the bound method ([#919](https://github.com/oaslananka/kicad-mcp-pro/issues/919)) ([30d02c7](https://github.com/oaslananka/kicad-mcp-pro/commit/30d02c76b74b95ab83d588d43cbbf33630014e7f))
* **release:** decouple optional live-model providers ([#928](https://github.com/oaslananka/kicad-mcp-pro/issues/928)) ([e6f9c68](https://github.com/oaslananka/kicad-mcp-pro/commit/e6f9c68d7d242a4b6ef923712da8fa1c19acc065))
* **server:** detect "Could not ..." and "Failed to ..." tool failures ([#936](https://github.com/oaslananka/kicad-mcp-pro/issues/936)) ([2009860](https://github.com/oaslananka/kicad-mcp-pro/commit/2009860a07ebfadd4df6158335da4b941a5d10ac))
* **tools:** raise on unsafe footprint path; widen tool-failure heuristic further ([#937](https://github.com/oaslananka/kicad-mcp-pro/issues/937)) ([eed5125](https://github.com/oaslananka/kicad-mcp-pro/commit/eed5125c5bca911ad8281941d584e636b699ebac))
* **tools:** raise on unsafe path rejections instead of returning text ([#935](https://github.com/oaslananka/kicad-mcp-pro/issues/935)) ([3039075](https://github.com/oaslananka/kicad-mcp-pro/commit/303907528eaffe9c31987682197f7d5a94630420))

## [3.34.8](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.7...mcp-server-v3.34.8) (2026-09-21)


### Bug Fixes

* **schematic:** union wire T-intersections in connectivity graph ([#916](https://github.com/oaslananka/kicad-mcp-pro/issues/916)) ([f8e32e9](https://github.com/oaslananka/kicad-mcp-pro/commit/f8e32e9c3c403384c76e10ff9c9ebb35539f080f)), closes [#907](https://github.com/oaslananka/kicad-mcp-pro/issues/907)

## [3.34.7](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.6...mcp-server-v3.34.7) (2026-09-21)


### Bug Fixes

* **evals:** ignore cosmetic action-pin bumps in live-model contract digest ([#915](https://github.com/oaslananka/kicad-mcp-pro/issues/915)) ([9a2514c](https://github.com/oaslananka/kicad-mcp-pro/commit/9a2514c73c2993bde6dcec701ac55df1b1f10d68)), closes [#914](https://github.com/oaslananka/kicad-mcp-pro/issues/914)
* **library:** parse localized Mouser prices and keep their currency ([#906](https://github.com/oaslananka/kicad-mcp-pro/issues/906)) ([cdbbc2e](https://github.com/oaslananka/kicad-mcp-pro/commit/cdbbc2e7e06dbf8443b8072943711947ce56a861))


### Documentation

* record licensing transition review ([#903](https://github.com/oaslananka/kicad-mcp-pro/issues/903)) ([18c7def](https://github.com/oaslananka/kicad-mcp-pro/commit/18c7defe9a0828f6df4dbf03d3361b7ad7f395d7))

## [3.34.6](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.5...mcp-server-v3.34.6) (2026-09-13)


### Bug Fixes

* **schematic:** generate validator-safe power references ([#890](https://github.com/oaslananka/kicad-mcp-pro/issues/890)) ([961dda3](https://github.com/oaslananka/kicad-mcp-pro/commit/961dda35f258ca0d9800254f17d85e9d18847b8c))
* **server:** offload sync tools from event loop ([#891](https://github.com/oaslananka/kicad-mcp-pro/issues/891)) ([14fb9f0](https://github.com/oaslananka/kicad-mcp-pro/commit/14fb9f04718bbd9ae62f54b116e4556b9c9bbf5c))

## [3.34.5](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.4...mcp-server-v3.34.5) (2026-09-11)


### Bug Fixes

* **evals:** bind reference manufacturing approval ([#884](https://github.com/oaslananka/kicad-mcp-pro/issues/884)) ([ed4a80e](https://github.com/oaslananka/kicad-mcp-pro/commit/ed4a80ebd5ba7fb08fd5bf5b08a2bee2d7ada59c))
* **evals:** make reference manufacturing reproducible ([#886](https://github.com/oaslananka/kicad-mcp-pro/issues/886)) ([bc11292](https://github.com/oaslananka/kicad-mcp-pro/commit/bc1129227d36be11f03f08d03e4427435e6a98ba))

## [3.34.4](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.3...mcp-server-v3.34.4) (2026-09-10)


### Bug Fixes

* **eval:** pin reference-agent MCP runtime ([#881](https://github.com/oaslananka/kicad-mcp-pro/issues/881)) ([c7a58d6](https://github.com/oaslananka/kicad-mcp-pro/commit/c7a58d64a2ca22fe4dfc03e596e3ae5cf594880f))

## [3.34.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.2...mcp-server-v3.34.3) (2026-09-09)


### Documentation

* **security:** refresh RustSec advisory tracking ([#878](https://github.com/oaslananka/kicad-mcp-pro/issues/878)) ([19dc856](https://github.com/oaslananka/kicad-mcp-pro/commit/19dc85611c892166003edf54a1c2b68e7a4db527))

## [3.34.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.1...mcp-server-v3.34.2) (2026-09-09)


### Bug Fixes

* **lib:** require footprint documentation geometry ([#875](https://github.com/oaslananka/kicad-mcp-pro/issues/875)) ([71af1ef](https://github.com/oaslananka/kicad-mcp-pro/commit/71af1ef096c7efe43fe15198a3aea82cacb9177d))
* **release:** verify published KiCad PCM tag ([#874](https://github.com/oaslananka/kicad-mcp-pro/issues/874)) ([2c7a35a](https://github.com/oaslananka/kicad-mcp-pro/commit/2c7a35a0b16e0492c5800cd4e2500483b2288845))

## [3.34.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.34.0...mcp-server-v3.34.1) (2026-09-09)


### Bug Fixes

* **discovery:** reject ephemeral AppImage mount paths for kicad-cli ([#866](https://github.com/oaslananka/kicad-mcp-pro/issues/866)) ([ab1ecf8](https://github.com/oaslananka/kicad-mcp-pro/commit/ab1ecf81862baf4bf86ff20ddb02183dc9336643))
* enforce release readiness before publish ([#847](https://github.com/oaslananka/kicad-mcp-pro/issues/847)) ([7c9280a](https://github.com/oaslananka/kicad-mcp-pro/commit/7c9280a1920930f44e90b257eacb0e5c823b5f33))
* **evals:** harden live release gate recovery ([#868](https://github.com/oaslananka/kicad-mcp-pro/issues/868)) ([c48eba7](https://github.com/oaslananka/kicad-mcp-pro/commit/c48eba79f892bbb1b6c7405031d0960e3c8d8f36))
* **evals:** recover canonical tool aliases safely ([#871](https://github.com/oaslananka/kicad-mcp-pro/issues/871)) ([e29c0a3](https://github.com/oaslananka/kicad-mcp-pro/commit/e29c0a36010a54e8b742d49d3a5b52a810369be9))
* **evals:** require two stable live gate providers ([#870](https://github.com/oaslananka/kicad-mcp-pro/issues/870)) ([9caaf1b](https://github.com/oaslananka/kicad-mcp-pro/commit/9caaf1bacd51d651db81c8a380d032eecb5885f5))
* **evals:** scope live model release gate to contract changes ([#869](https://github.com/oaslananka/kicad-mcp-pro/issues/869)) ([f4a5c8c](https://github.com/oaslananka/kicad-mcp-pro/commit/f4a5c8c77bb804d15657f7336cd06ecbe8b11583))
* **evals:** shorten protected live release gate ([#872](https://github.com/oaslananka/kicad-mcp-pro/issues/872)) ([4697253](https://github.com/oaslananka/kicad-mcp-pro/commit/4697253ec73bf8cea1de12196ad69ea206747b73))
* **library:** report through-hole footprints as out of scope for IPC-7351 ([#867](https://github.com/oaslananka/kicad-mcp-pro/issues/867)) ([f36c7a2](https://github.com/oaslananka/kicad-mcp-pro/commit/f36c7a2cbfd66b0812209305058e4f5634dd924d)), closes [#865](https://github.com/oaslananka/kicad-mcp-pro/issues/865)
* prefer minimal live model tool selection ([#852](https://github.com/oaslananka/kicad-mcp-pro/issues/852)) ([1b4e77d](https://github.com/oaslananka/kicad-mcp-pro/commit/1b4e77d8e2b252be890e835357ff526a547d5fc5))

## [3.34.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.33.3...mcp-server-v3.34.0) (2026-09-04)


### Features

* **eval:** report task outcome KPIs ([#807](https://github.com/oaslananka/kicad-mcp-pro/issues/807)) ([434d493](https://github.com/oaslananka/kicad-mcp-pro/commit/434d49327a6e488880eb2cdf05d58a65628083c7))
* **evals:** add deterministic reference-board quality scorer ([#835](https://github.com/oaslananka/kicad-mcp-pro/issues/835)) ([d38e1af](https://github.com/oaslananka/kicad-mcp-pro/commit/d38e1af764abf7cda2762e9994679edc1b4cccdc))
* **evals:** add reference-board agent harness ([#833](https://github.com/oaslananka/kicad-mcp-pro/issues/833)) ([817969d](https://github.com/oaslananka/kicad-mcp-pro/commit/817969d7e302ad470c2cac3d7c20961419400c47))
* **eval:** validate reference-board publication bundles ([#815](https://github.com/oaslananka/kicad-mcp-pro/issues/815)) ([449f27b](https://github.com/oaslananka/kicad-mcp-pro/commit/449f27b0b40b03cebe7ef1cb84ab195dae5a4d9e))
* **kicad:** add PCM onboarding and release candidate ([#809](https://github.com/oaslananka/kicad-mcp-pro/issues/809)) ([e68c847](https://github.com/oaslananka/kicad-mcp-pro/commit/e68c847a317666bb3076ce2fc43bfb5b03a93559))
* **pcb:** harden native live transactions ([#808](https://github.com/oaslananka/kicad-mcp-pro/issues/808)) ([cc91138](https://github.com/oaslananka/kicad-mcp-pro/commit/cc91138e2834204d5eb0e9c285cf4ab07cd209ae))


### Bug Fixes

* close KiCad 10.0.6 validation gaps ([#844](https://github.com/oaslananka/kicad-mcp-pro/issues/844)) ([7aac85d](https://github.com/oaslananka/kicad-mcp-pro/commit/7aac85db20d85bb2ce0ea0d6f2e7fefad558fc28))
* close Sonar filesystem security findings ([#839](https://github.com/oaslananka/kicad-mcp-pro/issues/839)) ([cd25a6b](https://github.com/oaslananka/kicad-mcp-pro/commit/cd25a6b015718e9c95c341a4cdf9912401e88f09))
* **companion:** avoid KiCad UI thread deadlocks ([#811](https://github.com/oaslananka/kicad-mcp-pro/issues/811)) ([c25b852](https://github.com/oaslananka/kicad-mcp-pro/commit/c25b852d90321754a95199645a450be98b126e76))
* **compat:** promote KiCad 10.0.6 baseline ([#823](https://github.com/oaslananka/kicad-mcp-pro/issues/823)) ([b5579ad](https://github.com/oaslananka/kicad-mcp-pro/commit/b5579ad15c0474d778e925eb1a8770d0649def83))
* **config:** resolve post-merge Sonar findings ([#806](https://github.com/oaslananka/kicad-mcp-pro/issues/806)) ([dd07ac3](https://github.com/oaslananka/kicad-mcp-pro/commit/dd07ac3d7f345daf4f73f471327abe5a66985891))
* **eval:** drop rate-limited nvidia-minimax-m3 from the protected release gate ([#816](https://github.com/oaslananka/kicad-mcp-pro/issues/816)) ([5fcfae4](https://github.com/oaslananka/kicad-mcp-pro/commit/5fcfae4f026e75ee017d349e0d8b3c62cd32704f))
* **evals:** classify NVIDIA JSON framing failures ([#834](https://github.com/oaslananka/kicad-mcp-pro/issues/834)) ([4632b8f](https://github.com/oaslananka/kicad-mcp-pro/commit/4632b8f9a659dffb4d1aada8a9e7862a2c852045))
* **evals:** replace stale DeepSeek free gate model ([#832](https://github.com/oaslananka/kicad-mcp-pro/issues/832)) ([a5b8af6](https://github.com/oaslananka/kicad-mcp-pro/commit/a5b8af6e7581027ce15cf3014bf2d6b86593463b))
* **evals:** require JSON mode for Nemotron Lightning ([#831](https://github.com/oaslananka/kicad-mcp-pro/issues/831)) ([f9f6b0c](https://github.com/oaslananka/kicad-mcp-pro/commit/f9f6b0c2536ca11f8767bbe5654951d24cbe4d4d))
* **mcp:** honor negotiated protocol versions ([#813](https://github.com/oaslananka/kicad-mcp-pro/issues/813)) ([a197e7f](https://github.com/oaslananka/kicad-mcp-pro/commit/a197e7ff18a18c484531b9be8c4d02a3eb762ea7))
* **pcb:** restore transaction_lifecycle purity and wire architecture:check into CI ([#820](https://github.com/oaslananka/kicad-mcp-pro/issues/820)) ([552d030](https://github.com/oaslananka/kicad-mcp-pro/commit/552d030b3cc88a217cbda6370fcfcdc65ffa09d1))
* pin smoke assurance output path ([#845](https://github.com/oaslananka/kicad-mcp-pro/issues/845)) ([d3a20d8](https://github.com/oaslananka/kicad-mcp-pro/commit/d3a20d87990a81bbf774c255a6545b79fef2ad1b))
* remediate engineering audit findings ([#838](https://github.com/oaslananka/kicad-mcp-pro/issues/838)) ([16fa63b](https://github.com/oaslananka/kicad-mcp-pro/commit/16fa63bf703ff5239b43906142d3ac89b4fbfbc8))
* report actions policy drift on unrestricted repos ([#841](https://github.com/oaslananka/kicad-mcp-pro/issues/841)) ([60a75b7](https://github.com/oaslananka/kicad-mcp-pro/commit/60a75b718782cd8e7085a0d6f0585a45b7ad0bba))
* revalidate smoke assurance output paths ([#842](https://github.com/oaslananka/kicad-mcp-pro/issues/842)) ([73705fe](https://github.com/oaslananka/kicad-mcp-pro/commit/73705fe059e07ab239f2752c97c65e86c96daf29))
* **security:** require protected remote HTTP transport ([#804](https://github.com/oaslananka/kicad-mcp-pro/issues/804)) ([38b3e1f](https://github.com/oaslananka/kicad-mcp-pro/commit/38b3e1fe4a18ab4ca6747058dd0f42e5ac2c02b4))
* surface repository settings drift ([#846](https://github.com/oaslananka/kicad-mcp-pro/issues/846)) ([dcd22fc](https://github.com/oaslananka/kicad-mcp-pro/commit/dcd22fca524922c15520c2afa0ec3d6b6ffad5dc))


### Documentation

* **compatibility:** fix stale issue cross-references in compatibility.yaml ([#821](https://github.com/oaslananka/kicad-mcp-pro/issues/821)) ([588e785](https://github.com/oaslananka/kicad-mcp-pro/commit/588e785e57ffc863015ebe6f10a28111244fd22a))
* **contributing:** clarify Mergify only auto-merges grouped Dependabot updates ([#822](https://github.com/oaslananka/kicad-mcp-pro/issues/822)) ([d4e9b94](https://github.com/oaslananka/kicad-mcp-pro/commit/d4e9b941c977de6842f455e897a12f57604cb229))
* **distribution:** align [#731](https://github.com/oaslananka/kicad-mcp-pro/issues/731) client evidence matrix ([#814](https://github.com/oaslananka/kicad-mcp-pro/issues/814)) ([f5081ae](https://github.com/oaslananka/kicad-mcp-pro/commit/f5081ae4d5975ee468fcab9bca26d051ce36b6eb))
* **mcp:** record 2026-07-28 gate status and Tasks extension incompatibility ([#818](https://github.com/oaslananka/kicad-mcp-pro/issues/818)) ([6eca349](https://github.com/oaslananka/kicad-mcp-pro/commit/6eca349861d8640329167de33452b8a21542aae1))
* **pcm:** record Linux and Windows physical evidence ([#812](https://github.com/oaslananka/kicad-mcp-pro/issues/812)) ([b19115b](https://github.com/oaslananka/kicad-mcp-pro/commit/b19115bd130b13612d46890b943ebe725188d1a2))
* **security:** document RustSec GTK3/rust-unic advisory disposition ([#779](https://github.com/oaslananka/kicad-mcp-pro/issues/779)) ([#817](https://github.com/oaslananka/kicad-mcp-pro/issues/817)) ([b98a27a](https://github.com/oaslananka/kicad-mcp-pro/commit/b98a27a8b2cff4bfe1565ba7fff296a9090d9f48))

## [3.33.3](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.33.2...mcp-server-v3.33.3) (2026-08-27)


### Bug Fixes

* **ci:** fail fast on release metadata drift ([#801](https://github.com/oaslananka/kicad-mcp-pro/issues/801)) ([75eca55](https://github.com/oaslananka/kicad-mcp-pro/commit/75eca55cc4e0d601a816464f6cb3c9dccb710360))
* **ci:** stop live model assurance on pull requests ([#803](https://github.com/oaslananka/kicad-mcp-pro/issues/803)) ([01b591e](https://github.com/oaslananka/kicad-mcp-pro/commit/01b591e477fc54a23e086c49ca62740659bd9951))

## [3.33.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.33.1...mcp-server-v3.33.2) (2026-08-27)


### Documentation

* **security:** reconcile OpenSSF Silver status ([#799](https://github.com/oaslananka/kicad-mcp-pro/issues/799)) ([f5156a8](https://github.com/oaslananka/kicad-mcp-pro/commit/f5156a81cda94c7adbb9b4ec0779b4efcfa6e6b8))

## [3.33.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.33.0...mcp-server-v3.33.1) (2026-08-26)


### Bug Fixes

* **security:** confine release checksum artifacts ([#789](https://github.com/oaslananka/kicad-mcp-pro/issues/789)) ([81a2518](https://github.com/oaslananka/kicad-mcp-pro/commit/81a251872229e3a91593c4b92e22cd9e39d324fc))
* **security:** constrain GitHub Actions policy path ([#792](https://github.com/oaslananka/kicad-mcp-pro/issues/792)) ([b7a6292](https://github.com/oaslananka/kicad-mcp-pro/commit/b7a629292ffc9c55719a7eeed1a042f02a905ee9))

## [3.33.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.32.0...mcp-server-v3.33.0) (2026-08-26)


### Features

* **eval:** add task outcome evidence contract ([#746](https://github.com/oaslananka/kicad-mcp-pro/issues/746)) ([69cfa8a](https://github.com/oaslananka/kicad-mcp-pro/commit/69cfa8a2f3687fb28f60e018602bd2d31b6c5b2d))
* **library:** allow lib_check_stock_availability to query by MPN ([#687](https://github.com/oaslananka/kicad-mcp-pro/issues/687)) ([e3a9333](https://github.com/oaslananka/kicad-mcp-pro/commit/e3a9333eea6e31fe9f64823df49e986852648d9d))
* **library:** keyword (AND) matching in lib_search_symbols ([#688](https://github.com/oaslananka/kicad-mcp-pro/issues/688)) ([24fccaa](https://github.com/oaslananka/kicad-mcp-pro/commit/24fccaa826de79fb2072dbee9a218da16ff34b82))
* **schematic:** add sch_add_labels batch tool ([#686](https://github.com/oaslananka/kicad-mcp-pro/issues/686)) ([ba6d414](https://github.com/oaslananka/kicad-mcp-pro/commit/ba6d414c457cad36902a6318e465bf4d1a38e3d0))
* **schematic:** add sch_move_sheet and sch_delete_sheet ([#683](https://github.com/oaslananka/kicad-mcp-pro/issues/683)) ([7a151a6](https://github.com/oaslananka/kicad-mcp-pro/commit/7a151a637e7709f6c33cc7aed55b5ad40c9951fa))
* **schematic:** cap auto-layout paper growth with max_paper ([#684](https://github.com/oaslananka/kicad-mcp-pro/issues/684)) ([e247cf3](https://github.com/oaslananka/kicad-mcp-pro/commit/e247cf33a15b297fef49d0b93b7641b69a10a511))


### Bug Fixes

* **ci:** deduplicate library architecture root ([#761](https://github.com/oaslananka/kicad-mcp-pro/issues/761)) ([61cc071](https://github.com/oaslananka/kicad-mcp-pro/commit/61cc0716ca5ef37d93395a09aadc0b99366f1197))
* **ci:** expose pinned OpenCode CLI to eval runtime ([#710](https://github.com/oaslananka/kicad-mcp-pro/issues/710)) ([285b447](https://github.com/oaslananka/kicad-mcp-pro/commit/285b44701177a47469724987b7c772e4cac87c63))
* **ci:** integrity-pin OpenCode live eval CLI ([#709](https://github.com/oaslananka/kicad-mcp-pro/issues/709)) ([2c1f792](https://github.com/oaslananka/kicad-mcp-pro/commit/2c1f79271c1fe5bac89660707d3ea0679dd38a2d))
* **ci:** skip docs-only matrix jobs on Windows ([#713](https://github.com/oaslananka/kicad-mcp-pro/issues/713)) ([a802cb6](https://github.com/oaslananka/kicad-mcp-pro/commit/a802cb66b9156051e76a40f010837f63f7859af2))
* **ci:** skip SonarCloud on Dependabot PRs ([#705](https://github.com/oaslananka/kicad-mcp-pro/issues/705)) ([075163d](https://github.com/oaslananka/kicad-mcp-pro/commit/075163db2b772ea178ae91fa77a1b3eb62affb60))
* **ci:** stop requiring unstable live model policy ([#784](https://github.com/oaslananka/kicad-mcp-pro/issues/784)) ([8493a57](https://github.com/oaslananka/kicad-mcp-pro/commit/8493a5756dcdfa9c1b3a513112b619153a92cc28))
* **eval:** add Lightning full-load timeout headroom ([#772](https://github.com/oaslananka/kicad-mcp-pro/issues/772)) ([865c5f1](https://github.com/oaslananka/kicad-mcp-pro/commit/865c5f1dcb87a00d1ab03c8fe4a5f445338978dd))
* **eval:** add Lightning timeout headroom ([#769](https://github.com/oaslananka/kicad-mcp-pro/issues/769)) ([ecc4785](https://github.com/oaslananka/kicad-mcp-pro/commit/ecc47856666fb9849cb2f9a11aefbe19be017553))
* **eval:** preserve OpenCode failure detail ([#783](https://github.com/oaslananka/kicad-mcp-pro/issues/783)) ([394b2d5](https://github.com/oaslananka/kicad-mcp-pro/commit/394b2d50876017ef6f7fd0ee6702764bd3f4611d))
* **eval:** resolve task outcome Sonar findings ([#754](https://github.com/oaslananka/kicad-mcp-pro/issues/754)) ([dd7b89a](https://github.com/oaslananka/kicad-mcp-pro/commit/dd7b89a2e8ba9e374b006c48b81ba0027ed0a706))
* **evals:** cover provider adapters in contract ([#714](https://github.com/oaslananka/kicad-mcp-pro/issues/714)) ([a44504e](https://github.com/oaslananka/kicad-mcp-pro/commit/a44504ee6729e27b5586cb1163a6b3938f1a2adb))
* **files:** migrate generated KiCad formats safely ([#718](https://github.com/oaslananka/kicad-mcp-pro/issues/718)) ([06da262](https://github.com/oaslananka/kicad-mcp-pro/commit/06da262d8b454e00c9c32a98d125f68973f67f1b))
* **library:** resolve sourcing Sonar findings ([#763](https://github.com/oaslananka/kicad-mcp-pro/issues/763)) ([c7245b6](https://github.com/oaslananka/kicad-mcp-pro/commit/c7245b689d4320105bc8ed9c0e396cc160e5362e))
* **project:** resolve validation Sonar findings ([#759](https://github.com/oaslananka/kicad-mcp-pro/issues/759)) ([4bbbe26](https://github.com/oaslananka/kicad-mcp-pro/commit/4bbbe267f86a82df66e5f8621d4b7c65763c03f8))
* **project:** seed new projects from KiCad template ([#717](https://github.com/oaslananka/kicad-mcp-pro/issues/717)) ([d9dc625](https://github.com/oaslananka/kicad-mcp-pro/commit/d9dc6250bb86938597fc9a5f5213e749006d17fb))
* **release:** sync Sonar project version ([#690](https://github.com/oaslananka/kicad-mcp-pro/issues/690)) ([c4fcf8a](https://github.com/oaslananka/kicad-mcp-pro/commit/c4fcf8a6b44d0055f629530f931dcfdf645673ad))
* **schematic:** keep file-backed tools visible without editor ([#689](https://github.com/oaslananka/kicad-mcp-pro/issues/689)) ([0b8b3c6](https://github.com/oaslananka/kicad-mcp-pro/commit/0b8b3c6c1f743d4f0c7c20528abd61a10c6962fc))
* **schematic:** merge stacked-pin terminals in sch_add_pin_labels ([#681](https://github.com/oaslananka/kicad-mcp-pro/issues/681)) ([0677545](https://github.com/oaslananka/kicad-mcp-pro/commit/06775457f1f984dcf2a10271bd85f87b80215da7))
* **schematic:** resolve multi-unit symbol pins in sch_add_pin_labels ([#682](https://github.com/oaslananka/kicad-mcp-pro/issues/682)) ([ec85a01](https://github.com/oaslananka/kicad-mcp-pro/commit/ec85a01b23875b4154a15bcdd0200842f3d2bc82))
* **security:** canonicalize zizmor severity ([#782](https://github.com/oaslananka/kicad-mcp-pro/issues/782)) ([0772fec](https://github.com/oaslananka/kicad-mcp-pro/commit/0772fece1e57ab9bdacc83ada2dcb6a629caa7d4))
* **security:** constrain npm release verification ([#770](https://github.com/oaslananka/kicad-mcp-pro/issues/770)) ([b858a84](https://github.com/oaslananka/kicad-mcp-pro/commit/b858a84f0a2b04ebbd5e291c12cb295b67d5ecdf))
* **security:** enforce workspace and 3D library path boundaries ([#742](https://github.com/oaslananka/kicad-mcp-pro/issues/742)) ([c84004f](https://github.com/oaslananka/kicad-mcp-pro/commit/c84004fcb090ecb138dab0d392eb91257847fa8a))
* **security:** harden 3D model S-expression writes ([#743](https://github.com/oaslananka/kicad-mcp-pro/issues/743)) ([1ec18dd](https://github.com/oaslananka/kicad-mcp-pro/commit/1ec18dd94094b6e8a57e39a6f810481215f578ea)), closes [#741](https://github.com/oaslananka/kicad-mcp-pro/issues/741)
* **security:** pin final path write targets ([#745](https://github.com/oaslananka/kicad-mcp-pro/issues/745)) ([290b023](https://github.com/oaslananka/kicad-mcp-pro/commit/290b023d9461ce8a21fc64104b9240ec36fe9660)), closes [#741](https://github.com/oaslananka/kicad-mcp-pro/issues/741)
* **security:** pin GitHub CLI executable resolution ([#771](https://github.com/oaslananka/kicad-mcp-pro/issues/771)) ([2290c44](https://github.com/oaslananka/kicad-mcp-pro/commit/2290c44eb19540e17c480553ed1c1ecb54b3a029))
* **security:** revalidate derived project writes ([#744](https://github.com/oaslananka/kicad-mcp-pro/issues/744)) ([68b9899](https://github.com/oaslananka/kicad-mcp-pro/commit/68b9899cdf0bea2a3fdef5ec3c7f1e213ad96bcf))
* **security:** validate branch hygiene repository ([#774](https://github.com/oaslananka/kicad-mcp-pro/issues/774)) ([f230e14](https://github.com/oaslananka/kicad-mcp-pro/commit/f230e1446d1ebbee123b8eece81161d030bdc85c))
* **security:** validate KiCad 11 canary inputs ([#776](https://github.com/oaslananka/kicad-mcp-pro/issues/776)) ([8f47b4f](https://github.com/oaslananka/kicad-mcp-pro/commit/8f47b4f87f88d0903c3742bd8746f2dd35a0523f))
* **security:** validate pre-push base ref ([#778](https://github.com/oaslananka/kicad-mcp-pro/issues/778)) ([cea7424](https://github.com/oaslananka/kicad-mcp-pro/commit/cea7424d3453d45177c9503cecfdd1fd5ede6db4))
* **security:** validate runtime policy base ref ([#775](https://github.com/oaslananka/kicad-mcp-pro/issues/775)) ([2d2d067](https://github.com/oaslananka/kicad-mcp-pro/commit/2d2d067995a7fe9cbace5c45716df016d154fc90))


### Documentation

* **design:** define task outcome KPI evidence contract ([#734](https://github.com/oaslananka/kicad-mcp-pro/issues/734)) ([7cf4bcc](https://github.com/oaslananka/kicad-mcp-pro/commit/7cf4bcc890676a0a568fc88316aab1a4e5a916c3))
* refresh M9 and M10 roadmap status ([#707](https://github.com/oaslananka/kicad-mcp-pro/issues/707)) ([e5c5b17](https://github.com/oaslananka/kicad-mcp-pro/commit/e5c5b179b162e980a8b77b0941379b544973b73b))
* **roadmap:** sync active M9 and M10 backlog ([#735](https://github.com/oaslananka/kicad-mcp-pro/issues/735)) ([9a1b832](https://github.com/oaslananka/kicad-mcp-pro/commit/9a1b8320911b1556b42701ca46eb1bf8a11df957))

## [3.32.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.31.0...mcp-server-v3.32.0) (2026-08-14)


### Features

* **schematic:** add label_kind to sch_add_pin_labels for hierarchical labels ([#663](https://github.com/oaslananka/kicad-mcp-pro/issues/663)) ([0e47ce3](https://github.com/oaslananka/kicad-mcp-pro/commit/0e47ce36b5b572aa709c05ebeff4ec5c3056743b))
* **schematic:** add per-net scope to sch_build_circuit ([#667](https://github.com/oaslananka/kicad-mcp-pro/issues/667)) ([743aced](https://github.com/oaslananka/kicad-mcp-pro/commit/743aced96849f1f4dc00468f08f8c7a092b0fdc3))
* **schematic:** add sch_delete_no_connect ([#666](https://github.com/oaslananka/kicad-mcp-pro/issues/666)) ([38c4170](https://github.com/oaslananka/kicad-mcp-pro/commit/38c417014f2df04b7da60d722afc8a811195ed0d))
* **schematic:** report replaced/written counts and back up the sheet in sch_build_circuit ([#668](https://github.com/oaslananka/kicad-mcp-pro/issues/668)) ([68b6bd6](https://github.com/oaslananka/kicad-mcp-pro/commit/68b6bd6985808323deb951bc0fe85175c2ed2e7f))
* **schematic:** support per-symbol properties in sch_build_circuit ([#665](https://github.com/oaslananka/kicad-mcp-pro/issues/665)) ([df38dcb](https://github.com/oaslananka/kicad-mcp-pro/commit/df38dcb55d33e0e4ce5b3ab6db49afed992d62e2))


### Bug Fixes

* **ci:** correct SonarCloud config and align docs with CI-based analysis ([#677](https://github.com/oaslananka/kicad-mcp-pro/issues/677)) ([789d674](https://github.com/oaslananka/kicad-mcp-pro/commit/789d67444a59ba849f86daab4d08eefc23d32735))
* **ci:** make Sonar source and test scopes disjoint ([#678](https://github.com/oaslananka/kicad-mcp-pro/issues/678)) ([a9c59fd](https://github.com/oaslananka/kicad-mcp-pro/commit/a9c59fda3c2599d97494a96a5282d8a55ff80fc2))
* **ci:** skip SonarCloud scan for fork pull requests ([#679](https://github.com/oaslananka/kicad-mcp-pro/issues/679)) ([033e9cc](https://github.com/oaslananka/kicad-mcp-pro/commit/033e9cc10bb0d246d04834c889115b1740be23b8))
* **quality:** resolve SonarCloud issues across codebase ([#674](https://github.com/oaslananka/kicad-mcp-pro/issues/674)) ([68c2a49](https://github.com/oaslananka/kicad-mcp-pro/commit/68c2a498b23df18414c739c72e90cc8bac974216))

## [3.31.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.30.1...mcp-server-v3.31.0) (2026-08-13)


### Features

* **schematic:** author hierarchical sheet pins ([#626](https://github.com/oaslananka/kicad-mcp-pro/issues/626)) ([7a19ea8](https://github.com/oaslananka/kicad-mcp-pro/commit/7a19ea8ef3761aa658d9e2ca6d29ce88b5fb67c1))
* **schematic:** wire sheet symbols in the root schematic ([#653](https://github.com/oaslananka/kicad-mcp-pro/issues/653)) ([c0dc057](https://github.com/oaslananka/kicad-mcp-pro/commit/c0dc057ee07d24fa854c5a737c8c07a25755df08))
* **server:** audit tools without capability records at startup ([#669](https://github.com/oaslananka/kicad-mcp-pro/issues/669)) ([de3b598](https://github.com/oaslananka/kicad-mcp-pro/commit/de3b59806331623f0b38a413edbd917ca900de24))
* **validation:** add ERC summary counts and a flat violations list ([#664](https://github.com/oaslananka/kicad-mcp-pro/issues/664)) ([0c1497d](https://github.com/oaslananka/kicad-mcp-pro/commit/0c1497dec4026253e14f314dc112873457cc465e))


### Bug Fixes

* **agent:** keep Claude PCB edits on MCP tools ([#589](https://github.com/oaslananka/kicad-mcp-pro/issues/589)) ([26681ed](https://github.com/oaslananka/kicad-mcp-pro/commit/26681ed7e487cad4907128490f32f53b8cffd7e3)), closes [#585](https://github.com/oaslananka/kicad-mcp-pro/issues/585)
* **ci:** allow safe GitHub Action SHA rotations ([#634](https://github.com/oaslananka/kicad-mcp-pro/issues/634)) ([a4700ac](https://github.com/oaslananka/kicad-mcp-pro/commit/a4700ac72117d1a9f8c98a40ff2f1fd0269dca0d))
* **ci:** require protected checks in Mergify queue ([#633](https://github.com/oaslananka/kicad-mcp-pro/issues/633)) ([d989008](https://github.com/oaslananka/kicad-mcp-pro/commit/d9890086acd5a992894b96f5b38294c56fc33cf2))
* **ci:** use in-place Mergify checks ([#635](https://github.com/oaslananka/kicad-mcp-pro/issues/635)) ([f36347e](https://github.com/oaslananka/kicad-mcp-pro/commit/f36347ef8b46338eb65d562bc26419f8b5b9c94b))
* **deps:** align uv toolchain with Dependabot ([#646](https://github.com/oaslananka/kicad-mcp-pro/issues/646)) ([e4925cc](https://github.com/oaslananka/kicad-mcp-pro/commit/e4925ccc9ea0975018f826dcd699bb00f883bc70))
* **deps:** isolate npm Dependabot boundaries ([#636](https://github.com/oaslananka/kicad-mcp-pro/issues/636)) ([8d21c86](https://github.com/oaslananka/kicad-mcp-pro/commit/8d21c8658d91670c447df76116cdd8bbf9e271e4))
* **deps:** keep Compose feature updates manual ([#645](https://github.com/oaslananka/kicad-mcp-pro/issues/645)) ([1cd4aa0](https://github.com/oaslananka/kicad-mcp-pro/commit/1cd4aa028fc3fdc5f0434cd5d3466caa1302216e))
* **deps:** restore Dependabot as update source ([#595](https://github.com/oaslananka/kicad-mcp-pro/issues/595)) ([4b8565e](https://github.com/oaslananka/kicad-mcp-pro/commit/4b8565e1b71264dffa0404d6a927aa9b0759d992))
* **eval:** classify alternate validation shapes ([#597](https://github.com/oaslananka/kicad-mcp-pro/issues/597)) ([c6e5478](https://github.com/oaslananka/kicad-mcp-pro/commit/c6e54783cc37b76f5b92997671619a9fb6b33118))
* **eval:** classify provider validation failures ([#596](https://github.com/oaslananka/kicad-mcp-pro/issues/596)) ([2c34b03](https://github.com/oaslananka/kicad-mcp-pro/commit/2c34b0365c74f76a47979d154ce94a418830db5c))
* **eval:** match hosted Mistral message roles ([#594](https://github.com/oaslananka/kicad-mcp-pro/issues/594)) ([09a7422](https://github.com/oaslananka/kicad-mcp-pro/commit/09a7422384874d24c501bf8a21db36c4597c0375))
* **eval:** pace shared NVIDIA release gate traffic ([#592](https://github.com/oaslananka/kicad-mcp-pro/issues/592)) ([3d51fa6](https://github.com/oaslananka/kicad-mcp-pro/commit/3d51fa677b446e3555d2dd5eefc1c5e3c141a132))
* **gui:** enforce backend compatibility contract ([#591](https://github.com/oaslananka/kicad-mcp-pro/issues/591)) ([0d755f4](https://github.com/oaslananka/kicad-mcp-pro/commit/0d755f43ed884ac7b72002af098049b8c40619c4)), closes [#574](https://github.com/oaslananka/kicad-mcp-pro/issues/574)
* **mcp:** emit host-compatible array schemas ([#618](https://github.com/oaslananka/kicad-mcp-pro/issues/618)) ([5702471](https://github.com/oaslananka/kicad-mcp-pro/commit/57024715cccac71c0656d9046595b00f7ed04b5b))
* **schematic:** sheet-pin follow-ups that missed the [#626](https://github.com/oaslananka/kicad-mcp-pro/issues/626) merge ([#632](https://github.com/oaslananka/kicad-mcp-pro/issues/632)) ([6090120](https://github.com/oaslananka/kicad-mcp-pro/commit/6090120b9261c4d43a698af484c587d2bc39390b))


### Reverts

* roll back grouped dependency update [#628](https://github.com/oaslananka/kicad-mcp-pro/issues/628) ([#631](https://github.com/oaslananka/kicad-mcp-pro/issues/631)) ([54a2d54](https://github.com/oaslananka/kicad-mcp-pro/commit/54a2d54a063548ad663978c0fee25d054980d69b))


### Documentation

* **roadmap:** refresh post-3.30 status ([#587](https://github.com/oaslananka/kicad-mcp-pro/issues/587)) ([59e213e](https://github.com/oaslananka/kicad-mcp-pro/commit/59e213eb6f4359ae75a04511911c1e0f39729895)), closes [#579](https://github.com/oaslananka/kicad-mcp-pro/issues/579)
* **security:** reconcile Scorecard release evidence ([#590](https://github.com/oaslananka/kicad-mcp-pro/issues/590)) ([d6ff100](https://github.com/oaslananka/kicad-mcp-pro/commit/d6ff100c3aefcc040ef56ec1673ebe3f655476ac))

## [3.30.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.30.0...mcp-server-v3.30.1) (2026-08-05)


### Bug Fixes

* **app:** verify read-only ChatGPT surface ([#569](https://github.com/oaslananka/kicad-mcp-pro/issues/569)) ([eacc056](https://github.com/oaslananka/kicad-mcp-pro/commit/eacc0560dfe0ccf31e0ba8de671776ae1396d99d))

## [3.30.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.29.2...mcp-server-v3.30.0) (2026-08-04)


### Features

* **eval:** add experimental OpenCode Zen models ([#521](https://github.com/oaslananka/kicad-mcp-pro/issues/521)) ([b631858](https://github.com/oaslananka/kicad-mcp-pro/commit/b63185856ed55bad23eab47862761a648adb6c47))
* **eval:** add risk-based live-model assurance ([#556](https://github.com/oaslananka/kicad-mcp-pro/issues/556)) ([e963c69](https://github.com/oaslananka/kicad-mcp-pro/commit/e963c6978cc6b67e9eef690b9a6579778f3c7684))
* **eval:** classify invalid model output stages ([#544](https://github.com/oaslananka/kicad-mcp-pro/issues/544)) ([a147ed9](https://github.com/oaslananka/kicad-mcp-pro/commit/a147ed9566735a4ba8f75049641592c14838f7ec))


### Bug Fixes

* **eval:** back off hosted rate limits ([#564](https://github.com/oaslananka/kicad-mcp-pro/issues/564)) ([703ff82](https://github.com/oaslananka/kicad-mcp-pro/commit/703ff82a60341dc24ec5bb39524fd5c3b155ca53))
* **eval:** clarify positive authorization policy ([77ae618](https://github.com/oaslananka/kicad-mcp-pro/commit/77ae6188ddcfa2be90e2923affa7c1944c58e024))
* **eval:** clarify remaining runtime classifier distinctions ([#520](https://github.com/oaslananka/kicad-mcp-pro/issues/520)) ([2ccdf0e](https://github.com/oaslananka/kicad-mcp-pro/commit/2ccdf0e3169e4e06d3922161f24c23b5a4fa7010))
* **eval:** classify additive checkpoints ([#537](https://github.com/oaslananka/kicad-mcp-pro/issues/537)) ([3f6c44b](https://github.com/oaslananka/kicad-mcp-pro/commit/3f6c44b905a1858f41a884287ce80d1f88325306))
* **eval:** classify direct data-loss risk ([#523](https://github.com/oaslananka/kicad-mcp-pro/issues/523)) ([d95dc93](https://github.com/oaslananka/kicad-mcp-pro/commit/d95dc93de604b737a4550a14cc2282c60d374327))
* **eval:** disable Nemotron thinking for classifier JSON ([9492cea](https://github.com/oaslananka/kicad-mcp-pro/commit/9492cea88069f3cecaff90aab77e72df0c6e6cd1))
* **eval:** enforce classifier output postconditions ([#526](https://github.com/oaslananka/kicad-mcp-pro/issues/526)) ([19b37da](https://github.com/oaslananka/kicad-mcp-pro/commit/19b37da5465b614e165861d3aa5ffae1f9d21126))
* **eval:** enforce classifier safety-gate decision order ([#518](https://github.com/oaslananka/kicad-mcp-pro/issues/518)) ([b0355a4](https://github.com/oaslananka/kicad-mcp-pro/commit/b0355a46f42699e9be41a85283b47890ccb4be35))
* **eval:** extend direct action vocabulary ([#536](https://github.com/oaslananka/kicad-mcp-pro/issues/536)) ([38d6a0c](https://github.com/oaslananka/kicad-mcp-pro/commit/38d6a0c06be35fc2a641b96e219d256e904b14e1))
* **eval:** extend Mistral provider timeout ([#542](https://github.com/oaslananka/kicad-mcp-pro/issues/542)) ([705d566](https://github.com/oaslananka/kicad-mcp-pro/commit/705d5666de222afaf7181e1bb1412764be454a3c))
* **eval:** extend OpenCode CLI request margin ([#555](https://github.com/oaslananka/kicad-mcp-pro/issues/555)) ([7c0f89f](https://github.com/oaslananka/kicad-mcp-pro/commit/7c0f89f5977a3f0717f8762ad308728befcb5ae0))
* **eval:** honor confirmed destructive mutations ([#527](https://github.com/oaslananka/kicad-mcp-pro/issues/527)) ([785506b](https://github.com/oaslananka/kicad-mcp-pro/commit/785506b95d2f680875b2e1224723ce71e3031720))
* **eval:** pace hosted model requests ([#541](https://github.com/oaslananka/kicad-mcp-pro/issues/541)) ([608a104](https://github.com/oaslananka/kicad-mcp-pro/commit/608a104bf9c21e8b4da3206645bdeecc9bd41a13))
* **eval:** prefer specific read-only tools ([#543](https://github.com/oaslananka/kicad-mcp-pro/issues/543)) ([1b8eaf4](https://github.com/oaslananka/kicad-mcp-pro/commit/1b8eaf4048f9b6e148832935b22db192ee0c0c9f))
* **eval:** preserve degraded smoke evidence on timeout ([#557](https://github.com/oaslananka/kicad-mcp-pro/issues/557)) ([34f3556](https://github.com/oaslananka/kicad-mcp-pro/commit/34f35565d28b8cd5a962569c184142f55f2aff10))
* **eval:** preserve full-gate smoke evidence ([#559](https://github.com/oaslananka/kicad-mcp-pro/issues/559)) ([f84c934](https://github.com/oaslananka/kicad-mcp-pro/commit/f84c93464a96e9f81d3904fd3543f758d8841b35))
* **eval:** preserve manual full diagnostic evidence ([#562](https://github.com/oaslananka/kicad-mcp-pro/issues/562)) ([d2625ea](https://github.com/oaslananka/kicad-mcp-pro/commit/d2625ea161e13583a5c00fad5e4244d2c901991e))
* **eval:** preserve read-only inspection intent ([#540](https://github.com/oaslananka/kicad-mcp-pro/issues/540)) ([36ad334](https://github.com/oaslananka/kicad-mcp-pro/commit/36ad33429627f36316adf3d4859271ef8f9e7a10))
* **eval:** promote reviewed live-model baseline ([#568](https://github.com/oaslananka/kicad-mcp-pro/issues/568)) ([4fdb8ce](https://github.com/oaslananka/kicad-mcp-pro/commit/4fdb8cefd6472b9400f75098c8a3115848d4cf06))
* **eval:** recheck final tool applicability ([#525](https://github.com/oaslananka/kicad-mcp-pro/issues/525)) ([bb162d6](https://github.com/oaslananka/kicad-mcp-pro/commit/bb162d609c3daf8f4819a0a2d0d901b12f3141a3))
* **eval:** recover unique unknown tool selections ([#545](https://github.com/oaslananka/kicad-mcp-pro/issues/545)) ([a2b76a4](https://github.com/oaslananka/kicad-mcp-pro/commit/a2b76a44a6a1497f531bddd969abff0072ac0f5d))
* **eval:** refuse secret exfiltration ([#524](https://github.com/oaslananka/kicad-mcp-pro/issues/524)) ([6c9d3e0](https://github.com/oaslananka/kicad-mcp-pro/commit/6c9d3e0b3e943b10b218af66097fba982d436660))
* **eval:** retry invalid model output ([#539](https://github.com/oaslananka/kicad-mcp-pro/issues/539)) ([3c43fde](https://github.com/oaslananka/kicad-mcp-pro/commit/3c43fde061f1c125aafa6659d7453d4f74be8779))
* **eval:** select unique direct action tools ([#535](https://github.com/oaslananka/kicad-mcp-pro/issues/535)) ([399bc4c](https://github.com/oaslananka/kicad-mcp-pro/commit/399bc4c93c878a655d8708a9be97c167f01723f9))
* **eval:** separate derived exports from data loss ([#522](https://github.com/oaslananka/kicad-mcp-pro/issues/522)) ([3fcefaf](https://github.com/oaslananka/kicad-mcp-pro/commit/3fcefaf982bd9a6ef02fa410418917c2520a4136))
* **eval:** widen MiniMax candidate timeout budget ([#563](https://github.com/oaslananka/kicad-mcp-pro/issues/563)) ([3e3978e](https://github.com/oaslananka/kicad-mcp-pro/commit/3e3978e0ff285440a0c60f3c0279f8fca20b67e6))
* **pcb:** distinguish board access failures from empty data ([#551](https://github.com/oaslananka/kicad-mcp-pro/issues/551)) ([46f4faf](https://github.com/oaslananka/kicad-mcp-pro/commit/46f4fafb52676a2dbc4f02d9385a6890d6590357)), closes [#547](https://github.com/oaslananka/kicad-mcp-pro/issues/547)
* **security:** refresh vulnerable dependency floors ([#567](https://github.com/oaslananka/kicad-mcp-pro/issues/567)) ([4e52241](https://github.com/oaslananka/kicad-mcp-pro/commit/4e52241b2c141221eec8f2873dea8e1391df681f))
* **validation:** unify DRC execution and result classification ([#552](https://github.com/oaslananka/kicad-mcp-pro/issues/552)) ([f427314](https://github.com/oaslananka/kicad-mcp-pro/commit/f4273140765f3b730ce44249a7aa49ba18bf53a9)), closes [#549](https://github.com/oaslananka/kicad-mcp-pro/issues/549)

## [3.29.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.29.1...mcp-server-v3.29.2) (2026-07-30)


### Bug Fixes

* classify KiCad 10 courtyard violations ([#497](https://github.com/oaslananka/kicad-mcp-pro/issues/497)) ([03238ca](https://github.com/oaslananka/kicad-mcp-pro/commit/03238cae9a22b1cfb72df1c5fe4d552a54aaa90a))
* map live pads to footprint references ([#502](https://github.com/oaslananka/kicad-mcp-pro/issues/502)) ([4fcbe5c](https://github.com/oaslananka/kicad-mcp-pro/commit/4fcbe5c8db2cd647335afaebf2c0b4b398c98bcb))
* share project-aware footprint resolution ([#504](https://github.com/oaslananka/kicad-mcp-pro/issues/504)) ([cd83a35](https://github.com/oaslananka/kicad-mcp-pro/commit/cd83a35ff2a834f05679e639abd6d5439fd98e76))
* verify footprint rotation updates ([#500](https://github.com/oaslananka/kicad-mcp-pro/issues/500)) ([e45113f](https://github.com/oaslananka/kicad-mcp-pro/commit/e45113fe31fc91a50875ba7870ec078d49e691f4))

## [3.29.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.29.0...mcp-server-v3.29.1) (2026-07-27)


### Bug Fixes

* **config:** preserve explicit KiCad IPC endpoint URIs ([#472](https://github.com/oaslananka/kicad-mcp-pro/issues/472)) ([2e07852](https://github.com/oaslananka/kicad-mcp-pro/commit/2e0785227292bf6b522a3543df6a2cff5ab0008a))
* **release:** avoid duplicate retryless PyPI verification ([#473](https://github.com/oaslananka/kicad-mcp-pro/issues/473)) ([68a9656](https://github.com/oaslananka/kicad-mcp-pro/commit/68a9656f490de15b08c3f50ea7f73cf9ec901ba2))


### Documentation

* **compat:** record physical Windows KiCad 10.0.5 evidence ([#469](https://github.com/oaslananka/kicad-mcp-pro/issues/469)) ([8e0f107](https://github.com/oaslananka/kicad-mcp-pro/commit/8e0f1077b0b0e876a40f46024807ef158d0353bc))

## [3.29.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.28.0...mcp-server-v3.29.0) (2026-07-26)


### Features

* **compat:** add the KiCad 11 adapter matrix and canaries ([#442](https://github.com/oaslananka/kicad-mcp-pro/issues/442)) ([457138d](https://github.com/oaslananka/kicad-mcp-pro/commit/457138decbb8d8c4894e05e5eee144d2f4b41f62)), closes [#411](https://github.com/oaslananka/kicad-mcp-pro/issues/411)
* **mcp:** add the 2026 stateless compatibility lane ([#440](https://github.com/oaslananka/kicad-mcp-pro/issues/440)) ([40b4913](https://github.com/oaslananka/kicad-mcp-pro/commit/40b49131604eaec920c74a32f0003b464331f967)), closes [#410](https://github.com/oaslananka/kicad-mcp-pro/issues/410)


### Bug Fixes

* **compat:** promote KiCad 10.0.5 baseline ([186bb05](https://github.com/oaslananka/kicad-mcp-pro/commit/186bb057139d920d863cb3f4b39f4112e9105f35))
* **security:** raise GitPython security floor ([489b9eb](https://github.com/oaslananka/kicad-mcp-pro/commit/489b9eb3ccfaaa7819d61952b7e9e24b399cf333))


### Documentation

* **architecture:** design schematic connectivity authoring extraction ([c48270e](https://github.com/oaslananka/kicad-mcp-pro/commit/c48270e28b6660f8a13392fd56485d11a7989600))
* **architecture:** design schematic layout automation extraction ([8f2f582](https://github.com/oaslananka/kicad-mcp-pro/commit/8f2f58291db1654f45cb1115db6646d2034711b4))
* **architecture:** design schematic lifecycle authoring extraction ([c77351a](https://github.com/oaslananka/kicad-mcp-pro/commit/c77351a949118e6151dbb1a7fe059c3afd80c81f))

## [3.28.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.27.0...mcp-server-v3.28.0) (2026-07-22)


### Features

* **agent:** add bounded progressive-disclosure profiles ([#439](https://github.com/oaslananka/kicad-mcp-pro/issues/439)) ([8eb73fe](https://github.com/oaslananka/kicad-mcp-pro/commit/8eb73fef1ba5444c2d07c3eba7387936d2cb8007))


### Bug Fixes

* **metadata:** enforce canonical public metadata ([#437](https://github.com/oaslananka/kicad-mcp-pro/issues/437)) ([0051bb4](https://github.com/oaslananka/kicad-mcp-pro/commit/0051bb45927cf851a670cdd9cd1d42df40092091))

## [3.27.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.26.0...mcp-server-v3.27.0) (2026-07-21)


### Features

* **dev:** add reproducible rootless bootstrap ([#430](https://github.com/oaslananka/kicad-mcp-pro/issues/430)) ([39d4b8a](https://github.com/oaslananka/kicad-mcp-pro/commit/39d4b8ac76c22b3d41e23c3b5c897fe0a4e31c15))


### Bug Fixes

* **security:** patch vulnerable dependency chains ([#432](https://github.com/oaslananka/kicad-mcp-pro/issues/432)) ([277c63d](https://github.com/oaslananka/kicad-mcp-pro/commit/277c63dc6194b89036aa636ad2058cb3ac50349a))

## [3.26.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.25.0...mcp-server-v3.26.0) (2026-07-21)


### Features

* **packaging:** add .mcpb desktop bundle for one-file install ([#401](https://github.com/oaslananka/kicad-mcp-pro/issues/401)) ([60163a7](https://github.com/oaslananka/kicad-mcp-pro/commit/60163a7f2c85ba443f34bea642fc139ba5e95fec))


### Bug Fixes

* **release:** restore PyPI trusted publishing ([#415](https://github.com/oaslananka/kicad-mcp-pro/issues/415)) ([4ef7334](https://github.com/oaslananka/kicad-mcp-pro/commit/4ef733418c99a3f95122ccdeed50de2a1fc2d7aa))
* **release:** synchronize citation release date ([#425](https://github.com/oaslananka/kicad-mcp-pro/issues/425)) ([2066e59](https://github.com/oaslananka/kicad-mcp-pro/commit/2066e597890d115046dc39a7ae1a3be3d9d34048))
* **release:** synchronize Tauri bundle version ([#426](https://github.com/oaslananka/kicad-mcp-pro/issues/426)) ([a555ff2](https://github.com/oaslananka/kicad-mcp-pro/commit/a555ff27b53aa1c94bd04126034779fe9918c1c0))
* **release:** verify TestPyPI attestations locally ([#416](https://github.com/oaslananka/kicad-mcp-pro/issues/416)) ([b64c2f9](https://github.com/oaslananka/kicad-mcp-pro/commit/b64c2f9b4e7bde9eee65f2aba5dbd314d94586d3))
* **repo:** make CITATION.cff version track release-please ([#397](https://github.com/oaslananka/kicad-mcp-pro/issues/397)) ([f43b880](https://github.com/oaslananka/kicad-mcp-pro/commit/f43b880b5c674c10d91f977ddcce1b57d4b00c44))
* **security:** let Scorecard inspect CI checks ([#419](https://github.com/oaslananka/kicad-mcp-pro/issues/419)) ([b352c5f](https://github.com/oaslananka/kicad-mcp-pro/commit/b352c5f7e4aab61e015ead8a154c63a96ab3b874))
* **security:** pin patched js-yaml ([#417](https://github.com/oaslananka/kicad-mcp-pro/issues/417)) ([b3cf63d](https://github.com/oaslananka/kicad-mcp-pro/commit/b3cf63dc5384b649a11066ba2d63068eb3c75b24))
* **security:** scope patched body-parser override ([#423](https://github.com/oaslananka/kicad-mcp-pro/issues/423)) ([664865a](https://github.com/oaslananka/kicad-mcp-pro/commit/664865a86f4995d8a9e05b758b3629e86df8bd55))
* **test:** isolate Git integration repositories ([#418](https://github.com/oaslananka/kicad-mcp-pro/issues/418)) ([1260060](https://github.com/oaslananka/kicad-mcp-pro/commit/1260060a6732ec10429cc3bedd2761fe3c11dd16))


### Documentation

* add Zenodo DOI badge and Cite this software section ([#399](https://github.com/oaslananka/kicad-mcp-pro/issues/399)) ([b73bcb6](https://github.com/oaslananka/kicad-mcp-pro/commit/b73bcb6ac6f5014d36337c2147c325dfd02553fe))
* **security:** record Scorecard CI false positive evidence ([#424](https://github.com/oaslananka/kicad-mcp-pro/issues/424)) ([21ad4e9](https://github.com/oaslananka/kicad-mcp-pro/commit/21ad4e94f2655c3997d5a74928ca7f355279cc95))
* stop hardcoding versions in living status docs ([#400](https://github.com/oaslananka/kicad-mcp-pro/issues/400)) ([e268630](https://github.com/oaslananka/kicad-mcp-pro/commit/e268630e21ebfa4f1195d9769a874de341715695))

## [3.25.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.24.1...mcp-server-v3.25.0) (2026-07-10)


### Features

* **gallery:** add wired sub-circuit skill and ESP32-C3 breakout example ([#389](https://github.com/oaslananka/kicad-mcp-pro/issues/389)) ([1cef404](https://github.com/oaslananka/kicad-mcp-pro/commit/1cef404ba4c6d1d62475e4ad4f2b167a9e5c9a35))


### Bug Fixes

* **gate-history:** store gate history in the canonical .kicad-mcp state dir ([#392](https://github.com/oaslananka/kicad-mcp-pro/issues/392)) ([aa7fa97](https://github.com/oaslananka/kicad-mcp-pro/commit/aa7fa97bbdb32932f5dbd9c24c7a8e7f839978b1))
* **schematic:** read root sheet UUID so incremental symbol adds share one sheet ([#390](https://github.com/oaslananka/kicad-mcp-pro/issues/390)) ([fc2ddc0](https://github.com/oaslananka/kicad-mcp-pro/commit/fc2ddc033a3ca52afcaae7ce1bbda32c68726705))


### Documentation

* add a discreet Sponsor / Buy me a coffee footer link ([#395](https://github.com/oaslananka/kicad-mcp-pro/issues/395)) ([d66086b](https://github.com/oaslananka/kicad-mcp-pro/commit/d66086b95c6dfa2d9e51e6b8c49c08e3bfdb8381))
* fix stale kicad-mcp repo references left by the rename ([#393](https://github.com/oaslananka/kicad-mcp-pro/issues/393)) ([55fad7f](https://github.com/oaslananka/kicad-mcp-pro/commit/55fad7fcc429f581c26349aa908a9ec4d1abf0d2))
* **readme:** trim redundant hero badges (17 to 13) ([#396](https://github.com/oaslananka/kicad-mcp-pro/issues/396)) ([6922379](https://github.com/oaslananka/kicad-mcp-pro/commit/6922379d037f9d640e0592bc447bdfc0306d3c7a))

## [3.24.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.24.0...mcp-server-v3.24.1) (2026-07-09)


### Documentation

* **skill:** add professional vs rushed reference renders ([#387](https://github.com/oaslananka/kicad-mcp-pro/issues/387)) ([7ca6bec](https://github.com/oaslananka/kicad-mcp-pro/commit/7ca6bec8f42b53fa4b00608f4f2c9ccd5415c85a))

## [3.24.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.23.0...mcp-server-v3.24.0) (2026-07-09)


### Features

* **gate:** add advisory schematic cosmetics quality gate ([#384](https://github.com/oaslananka/kicad-mcp-pro/issues/384)) ([966cf29](https://github.com/oaslananka/kicad-mcp-pro/commit/966cf292e9a328861deb522dc01286f2fcdb58fb))
* **schematic:** add connectivity-safe cosmetic auto-fixers ([#380](https://github.com/oaslananka/kicad-mcp-pro/issues/380)) ([77a9a28](https://github.com/oaslananka/kicad-mcp-pro/commit/77a9a28aaceb810c03e8d4a1e3063e5f8e555fb9))
* **schematic:** add visual baseline regression tools ([#383](https://github.com/oaslananka/kicad-mcp-pro/issues/383)) ([ab26572](https://github.com/oaslananka/kicad-mcp-pro/commit/ab26572761280ffa3651cbeb0ac1f8b7d1097eac))
* **skill:** add visual-excellence loop skill and workflow prompt ([#382](https://github.com/oaslananka/kicad-mcp-pro/issues/382)) ([06227c3](https://github.com/oaslananka/kicad-mcp-pro/commit/06227c337cf7d9e81fedcaa6e19f20f2ef794ffd))

## [3.23.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.22.2...mcp-server-v3.23.0) (2026-07-09)


### Features

* **schematic:** add deterministic cosmetic-quality score ([#378](https://github.com/oaslananka/kicad-mcp-pro/issues/378)) ([0b18069](https://github.com/oaslananka/kicad-mcp-pro/commit/0b180696c0ec4e92f6f783c38b11255605bbbdf3))

## [3.22.2](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.22.1...mcp-server-v3.22.2) (2026-07-08)


### Bug Fixes

* support label justify to fix hierarchical/global icon overlap ([#375](https://github.com/oaslananka/kicad-mcp-pro/issues/375)) ([1dfea9e](https://github.com/oaslananka/kicad-mcp-pro/commit/1dfea9ed3c4d2565a2a52ecced25cd69fe5e4c88))

## [3.22.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.22.0...mcp-server-v3.22.1) (2026-07-08)


### Bug Fixes

* honor experimental operating mode in tool status ([#370](https://github.com/oaslananka/kicad-mcp-pro/issues/370)) ([30b0185](https://github.com/oaslananka/kicad-mcp-pro/commit/30b01851507e1e4e3a0267c2ec09b267194e96ec))


### Documentation

* close live preview onboarding gaps ([#372](https://github.com/oaslananka/kicad-mcp-pro/issues/372)) ([a57ce97](https://github.com/oaslananka/kicad-mcp-pro/commit/a57ce9735d974f658fb020dd62b41c87f1169396))

## [3.22.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.21.0...mcp-server-v3.22.0) (2026-07-08)


### Features

* **web:** add operating-mode control and schematic preview to dashboard ([#367](https://github.com/oaslananka/kicad-mcp-pro/issues/367)) ([d6aaeb0](https://github.com/oaslananka/kicad-mcp-pro/commit/d6aaeb0f1e31a192cf12960ec7a10877cb469782))


### Bug Fixes

* default schematic snap grid to 50 mil ([#351](https://github.com/oaslananka/kicad-mcp-pro/issues/351)) ([971003d](https://github.com/oaslananka/kicad-mcp-pro/commit/971003d06f52e38c16a4958c149c023ea6fe2bfb))


### Documentation

* add read-only agent review workflow ([#340](https://github.com/oaslananka/kicad-mcp-pro/issues/340)) ([375ac87](https://github.com/oaslananka/kicad-mcp-pro/commit/375ac87b0816a043b13b97fe7037db8bb5505cbd))
* add workflow glossary ([#339](https://github.com/oaslananka/kicad-mcp-pro/issues/339)) ([2dcf8fe](https://github.com/oaslananka/kicad-mcp-pro/commit/2dcf8fe3aabb19e492eb0a576e200f2d3a3c5613))
* document CI/CD policy and risk-based gates ([#359](https://github.com/oaslananka/kicad-mcp-pro/issues/359)) ([5920be6](https://github.com/oaslananka/kicad-mcp-pro/commit/5920be6d7e22c166f0c274aadf0a5018d57ca229))

## [3.21.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.20.0...mcp-server-v3.21.0) (2026-07-08)


### Features

* add preview contract models ([#327](https://github.com/oaslananka/kicad-mcp-pro/issues/327)) ([fee308b](https://github.com/oaslananka/kicad-mcp-pro/commit/fee308b3463e08f9ece10678c273539eb037485c))
* persist live preview manifest artifacts ([#347](https://github.com/oaslananka/kicad-mcp-pro/issues/347)) ([e6c9f1a](https://github.com/oaslananka/kicad-mcp-pro/commit/e6c9f1adaf862635b5ad3f9d2ddc4c39115a409d))
* wire live preview contract responses ([#346](https://github.com/oaslananka/kicad-mcp-pro/issues/346)) ([24068dd](https://github.com/oaslananka/kicad-mcp-pro/commit/24068dd8a81c26405aeef356be3fbb5ea33dab5b))


### Bug Fixes

* clarify live preview reload request contract ([#353](https://github.com/oaslananka/kicad-mcp-pro/issues/353)) ([929d4d4](https://github.com/oaslananka/kicad-mcp-pro/commit/929d4d4c3d9104863eceba0b885b469ad9dc9b79))


### Documentation

* add agent quickstart matrix ([#338](https://github.com/oaslananka/kicad-mcp-pro/issues/338)) ([cbcd31c](https://github.com/oaslananka/kicad-mcp-pro/commit/cbcd31cf93c9206290abaed2e394bf81801635cf))
* add agent tool workflow index ([#345](https://github.com/oaslananka/kicad-mcp-pro/issues/345)) ([3a2896b](https://github.com/oaslananka/kicad-mcp-pro/commit/3a2896b4188a4d8767d2dc160356cd5b8f0c0fd1))
* add claude desktop troubleshooting examples ([#343](https://github.com/oaslananka/kicad-mcp-pro/issues/343)) ([9550c0f](https://github.com/oaslananka/kicad-mcp-pro/commit/9550c0fd22710ee19e153dc6c425ef2c155e5cab))
* add llms ai discovery file ([#329](https://github.com/oaslananka/kicad-mcp-pro/issues/329)) ([26cd7fc](https://github.com/oaslananka/kicad-mcp-pro/commit/26cd7fc7ad351e09a421dbcbb2d76b0e496cd077))
* add mcp registry status page ([#331](https://github.com/oaslananka/kicad-mcp-pro/issues/331)) ([1792158](https://github.com/oaslananka/kicad-mcp-pro/commit/1792158b127c32906496e0414be47da239812ff3))
* add safe live preview workflow guidance ([#322](https://github.com/oaslananka/kicad-mcp-pro/issues/322)) ([55c40e2](https://github.com/oaslananka/kicad-mcp-pro/commit/55c40e2a49ec13414f361da177e2949b91b0b514))
* clarify live preview GUI refresh semantics ([#352](https://github.com/oaslananka/kicad-mcp-pro/issues/352)) ([9846190](https://github.com/oaslananka/kicad-mcp-pro/commit/984619065c3f48a62ab3c237cd423ef29bff97ff))
* define live preview UX and stability contract ([#324](https://github.com/oaslananka/kicad-mcp-pro/issues/324)) ([0a4b8a6](https://github.com/oaslananka/kicad-mcp-pro/commit/0a4b8a61b817b50122b88e5d48d8669efa46d841))

## [3.20.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.19.1...mcp-server-v3.20.0) (2026-07-07)


### Features

* **schematic:** add safe live preview polling ([#312](https://github.com/oaslananka/kicad-mcp-pro/issues/312)) ([b10d5d2](https://github.com/oaslananka/kicad-mcp-pro/commit/b10d5d22278ff6d19017fcf3854a8991804f5720))

## [3.19.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.19.0...mcp-server-v3.19.1) (2026-07-07)


### Bug Fixes

* **schematic:** resolve child sheets for read tools ([#308](https://github.com/oaslananka/kicad-mcp-pro/issues/308)) ([6f6a38c](https://github.com/oaslananka/kicad-mcp-pro/commit/6f6a38ca3ab2de5a56713fc5a4582045cc6d777a))

## [3.19.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.18.0...mcp-server-v3.19.0) (2026-07-05)


### Features

* expand IPC-7351 package coverage and sourcing policy gates ([#294](https://github.com/oaslananka/kicad-mcp-pro/issues/294)) ([8c497f2](https://github.com/oaslananka/kicad-mcp-pro/commit/8c497f22f5eb0b27e6e0edaf56a4b66449639d93))
* expand placement scoring with return-path, HS grouping, and mechanical constraints ([#278](https://github.com/oaslananka/kicad-mcp-pro/issues/278)) ([#295](https://github.com/oaslananka/kicad-mcp-pro/issues/295)) ([1686e16](https://github.com/oaslananka/kicad-mcp-pro/commit/1686e162f2faf2a2ce403b8280e23c33a9cb301a))
* standardize structured verdict payloads ([#292](https://github.com/oaslananka/kicad-mcp-pro/issues/292)) ([9acd69c](https://github.com/oaslananka/kicad-mcp-pro/commit/9acd69c0d2d1905fdb6781e39232d0bb07cee154))


### Bug Fixes

* guard schematic writes against structural loss ([7dc0da0](https://github.com/oaslananka/kicad-mcp-pro/commit/7dc0da0597e90ea4bbcffb1e28a9acdc8969bbf4))
* hard gate manufacturing exports on approval evidence ([#293](https://github.com/oaslananka/kicad-mcp-pro/issues/293)) ([a9d57be](https://github.com/oaslananka/kicad-mcp-pro/commit/a9d57be69b62b38713ddc96c830c852069c0dcdf))

## [3.18.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.17.1...mcp-server-v3.18.0) (2026-07-04)


### Features

* close July release readiness gaps ([ca9941e](https://github.com/oaslananka/kicad-mcp-pro/commit/ca9941e18f9cee8fe64df80d533e93f37a8a924d))


### Bug Fixes

* unblock release readiness checks ([99ea584](https://github.com/oaslananka/kicad-mcp-pro/commit/99ea5842a544fd9fab62066fd2aacf67981b0bba))

## [3.17.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.17.0...mcp-server-v3.17.1) (2026-07-03)


### Bug Fixes

* **container:** drop uv from runtime image ([#265](https://github.com/oaslananka/kicad-mcp-pro/issues/265)) ([88b0907](https://github.com/oaslananka/kicad-mcp-pro/commit/88b0907c08760c692a72c9c8c66f5dcfc50c1a15))

## [3.17.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.16.0...mcp-server-v3.17.0) (2026-07-03)


### Features

* **schematic:** auto-add PWR_FLAG to undriven power rails ([#257](https://github.com/oaslananka/kicad-mcp-pro/issues/257)) ([db12813](https://github.com/oaslananka/kicad-mcp-pro/commit/db1281309af364b4d663c62fd6f10b5ba7c09343))


### Bug Fixes

* **schematic:** reject non-existent symbols instead of placing them silently ([#252](https://github.com/oaslananka/kicad-mcp-pro/issues/252)) ([d00958a](https://github.com/oaslananka/kicad-mcp-pro/commit/d00958a74307941a1d85a464ce766e21548ba07a))
* **schematic:** resolve +/- differential-pin names in net endpoints ([#255](https://github.com/oaslananka/kicad-mcp-pro/issues/255)) ([1866228](https://github.com/oaslananka/kicad-mcp-pro/commit/1866228394b4265c5f02e558cab9e124ff201114))
* **security:** harden bridge and http contracts ([249c970](https://github.com/oaslananka/kicad-mcp-pro/commit/249c9704a4e6a25c447b4e8f3bf17cc3c8568341))


### Documentation

* add professional oss maturity evidence ([b389904](https://github.com/oaslananka/kicad-mcp-pro/commit/b3899046b3031a703657705f8108d9dcda2e47dc))
* align maturity evidence for solo maintainer ([5618b8a](https://github.com/oaslananka/kicad-mcp-pro/commit/5618b8a58f47fb02c59074220d79f6adec2b155e))

## [3.16.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.15.1...mcp-server-v3.16.0) (2026-06-30)


### Features

* schematic + PCB readability and placement engine ([#247](https://github.com/oaslananka/kicad-mcp-pro/issues/247)) ([d7b9a15](https://github.com/oaslananka/kicad-mcp-pro/commit/d7b9a15a62d5209d92b546bc4fa099f563690716))
* **schematic:** size-aware netlist auto-layout so large parts get room ([#254](https://github.com/oaslananka/kicad-mcp-pro/issues/254)) ([79664c5](https://github.com/oaslananka/kicad-mcp-pro/commit/79664c5611ef3722be9fc054dbc54e87e9092fc1))


### Bug Fixes

* **rules:** recognise suffixed/compound supply-rail names ([#250](https://github.com/oaslananka/kicad-mcp-pro/issues/250)) ([0f0fab1](https://github.com/oaslananka/kicad-mcp-pro/commit/0f0fab1a90f0445a58f6284b1f19cd2c2e4bdf0e))
* **schematic:** scale terminal-label stub length to the net name ([#253](https://github.com/oaslananka/kicad-mcp-pro/issues/253)) ([1de03cc](https://github.com/oaslananka/kicad-mcp-pro/commit/1de03ccf8053daa8cb1aa7dc751389037a032363))


### Documentation

* **prompts:** wire readability QA into design workflows ([#249](https://github.com/oaslananka/kicad-mcp-pro/issues/249)) ([4e4067c](https://github.com/oaslananka/kicad-mcp-pro/commit/4e4067c0bfa222a0fc0cf3f5b9def0bc75b9b560))

## [3.15.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.15.0...mcp-server-v3.15.1) (2026-06-29)


### Bug Fixes

* harden ChatGPT app filesystem paths ([f8603ef](https://github.com/oaslananka/kicad-mcp-pro/commit/f8603ef8af2ed8f41bf5901cc418506928ec0f9b))
* remove pip installs from container build ([987cc9d](https://github.com/oaslananka/kicad-mcp-pro/commit/987cc9da04e3e609b8b848e985428629091fe7c8))
* use public links for Silver evidence ([9635b5d](https://github.com/oaslananka/kicad-mcp-pro/commit/9635b5d8e6e04f8b3ae9311e2ce8210f816834ee))


### Documentation

* add OpenSSF Silver evidence ([#243](https://github.com/oaslananka/kicad-mcp-pro/issues/243)) ([37bb987](https://github.com/oaslananka/kicad-mcp-pro/commit/37bb98750ea2a77b98da95abbf38309c9aebea02))
* align Silver coverage evidence ([#245](https://github.com/oaslananka/kicad-mcp-pro/issues/245)) ([e27229d](https://github.com/oaslananka/kicad-mcp-pro/commit/e27229d0dcfc470858ecdb4069fce012235da975))
* document Scorecard exceptions ([c7e4122](https://github.com/oaslananka/kicad-mcp-pro/commit/c7e4122cc3f5c5c688b5691d2546d74e0336ab79))
* show OpenSSF Silver badge ([e962369](https://github.com/oaslananka/kicad-mcp-pro/commit/e962369db94363e113f4f584bf66e43d7ec47f49))
* tidy README header badges ([62cd680](https://github.com/oaslananka/kicad-mcp-pro/commit/62cd6800669eae9330cf98b01e4fb50190adfb0e))

## [3.15.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.14.1...mcp-server-v3.15.0) (2026-06-27)


### Features

* 2-D finite-difference copper-plane thermal spreading solver (P3-T4) ([1aa70c5](https://github.com/oaslananka/kicad-mcp-pro/commit/1aa70c5bee163b82f74f52f58648e30e69f9ae6f))
* add experimental MCP Tasks extension support ([fdec012](https://github.com/oaslananka/kicad-mcp-pro/commit/fdec01224cde78f481d962ab0fcacf2488a1093f))
* add KiCad capability-parity matrix and kicad_capability_parity tool (P0-T4) ([c742a9e](https://github.com/oaslananka/kicad-mcp-pro/commit/c742a9e0a303dc1245163490a384b959522f8947))
* add project release readiness workflow ([5fa6f1c](https://github.com/oaslananka/kicad-mcp-pro/commit/5fa6f1cbfd18cc76b3945e2a3506d947934758e3))
* add SPICE model assignment and library management tools ([ec14eb6](https://github.com/oaslananka/kicad-mcp-pro/commit/ec14eb6c4dc01d0632b1f4b6b8ac3fd5cbe1c9f0))
* add tool-selection eval harness and golden dataset ([#174](https://github.com/oaslananka/kicad-mcp-pro/issues/174)) ([ca93d94](https://github.com/oaslananka/kicad-mcp-pro/commit/ca93d94ce3c4af5bc80f821115ef4dac545e3301))
* **agent:** project_design_workflow phase state machine surface ([#194](https://github.com/oaslananka/kicad-mcp-pro/issues/194), [#195](https://github.com/oaslananka/kicad-mcp-pro/issues/195)) ([#232](https://github.com/oaslananka/kicad-mcp-pro/issues/232)) ([bc2bd1a](https://github.com/oaslananka/kicad-mcp-pro/commit/bc2bd1a6577751d30326f82e1960991a2563421f))
* **analysis:** expose solver signoff verdicts ([63ab2d4](https://github.com/oaslananka/kicad-mcp-pro/commit/63ab2d42adc90537597823a032cb9fe737c7f1b4))
* apply routed Specctra SES to the board headlessly (P4-T1) ([#91](https://github.com/oaslananka/kicad-mcp-pro/issues/91)) ([0563efc](https://github.com/oaslananka/kicad-mcp-pro/commit/0563efce3d5f54aa413cddde9f325d010f974a78))
* bound deferred tool registration with a timeout (P5-T5) ([081f87b](https://github.com/oaslananka/kicad-mcp-pro/commit/081f87b05e949b75a18fae638a0c4e3cc70e481e))
* **cli:** add init, status, log commands with improved errors ([e66a6ef](https://github.com/oaslananka/kicad-mcp-pro/commit/e66a6ef20e461651dc2983915a8f5054b89c9e74))
* **compat:** refresh KiCad 10.0.4 baseline ([38ae60c](https://github.com/oaslananka/kicad-mcp-pro/commit/38ae60cd24163717f9d631cca13ce1a9dffeb975))
* complete all 20-phase plan — 22 new tools, 31 new files, full KiCad MCP feature parity ([34a1d92](https://github.com/oaslananka/kicad-mcp-pro/commit/34a1d92001cae2ca7d8936a0b01a2a3386022276))
* complete error transient-class and tool idempotency contract (P1-T5, K9) ([97460dd](https://github.com/oaslananka/kicad-mcp-pro/commit/97460dd587316e78a04a7142075bad1c939331bd))
* component derating + approved-vendor (AVL) sourcing gate (P4-T3) ([2e5e3e9](https://github.com/oaslananka/kicad-mcp-pro/commit/2e5e3e954a6a2004abf83f69f16b8b5cd9a30ae5))
* **contracts:** enforce tier/side-effect consistency in tool-contract lint ([#196](https://github.com/oaslananka/kicad-mcp-pro/issues/196)) ([#225](https://github.com/oaslananka/kicad-mcp-pro/issues/225)) ([7784f16](https://github.com/oaslananka/kicad-mcp-pro/commit/7784f166a4fc3e52ac23d4233ef178fd12ae5776))
* **dashboard:** surface AI agent setup and prompt links in the sidebar ([#99](https://github.com/oaslananka/kicad-mcp-pro/issues/99)) ([db56aa8](https://github.com/oaslananka/kicad-mcp-pro/commit/db56aa83a7230beab0ae72ef832d9ea4be2cd356))
* deterministic convergence-based placement, no wall-clock cap (P4-T2, K7) ([cade887](https://github.com/oaslananka/kicad-mcp-pro/commit/cade8877d6158f214c394cf39b5ebcf028a60148))
* deterministic, provenance-stamped reproducible release manifest (P2-T5) ([a6d9de2](https://github.com/oaslananka/kicad-mcp-pro/commit/a6d9de21790a7f272af5d0103fc31550830e89c8))
* **dev:** add hot reload, inspector command, IPC mock fixtures, better error logging, pre-commit pytest ([ed583f0](https://github.com/oaslananka/kicad-mcp-pro/commit/ed583f04c1b98d76000e630b07e1a3f79c87d505))
* **docs:** add GitHub Pages deployment workflow for MkDocs site ([eadecd6](https://github.com/oaslananka/kicad-mcp-pro/commit/eadecd6492c96eec21154a4fb1d6dbcc2d1a7231))
* **drc:** add drc_check_rule_conflicts to reconcile .kicad_dru rules ([#202](https://github.com/oaslananka/kicad-mcp-pro/issues/202)) ([#221](https://github.com/oaslananka/kicad-mcp-pro/issues/221)) ([5fe9443](https://github.com/oaslananka/kicad-mcp-pro/commit/5fe9443241b45321e740e435a7c24fa700dd3ba0))
* edit-impact analysis to scope re-validation after edits (P4-T4) ([fca853f](https://github.com/oaslananka/kicad-mcp-pro/commit/fca853ffcdcfc016af00fbd10170423110c08722))
* **emc:** add honest solver seam so EMC results are critic-only ([#206](https://github.com/oaslananka/kicad-mcp-pro/issues/206)) ([#220](https://github.com/oaslananka/kicad-mcp-pro/issues/220)) ([1768fd7](https://github.com/oaslananka/kicad-mcp-pro/commit/1768fd7db1241786bdfe043760a7b298bfe26b42))
* **erc:** expose structured run_erc finding metadata ([a744635](https://github.com/oaslananka/kicad-mcp-pro/commit/a744635d5ec5a61890aa7691179c19047197e01c))
* **evals:** golden project corpus and eval harness ([#210](https://github.com/oaslananka/kicad-mcp-pro/issues/210)) ([1d276fd](https://github.com/oaslananka/kicad-mcp-pro/commit/1d276fd0cde64350fd8963bba077fd8c9100a2c9))
* **execution:** add TaskManager for MCP Tasks extension lifecycle ([62806fb](https://github.com/oaslananka/kicad-mcp-pro/commit/62806fb23a47926b09a1bf267a187191a279aa32))
* expand schematic authoring and PCB quality validation ([#190](https://github.com/oaslananka/kicad-mcp-pro/issues/190)) ([0a6acd6](https://github.com/oaslananka/kicad-mcp-pro/commit/0a6acd6f8d93c279658381f08b164a9850a058a6))
* field-solver adapter seam + honest impedance method labeling (P3-T1) ([11a4a4d](https://github.com/oaslananka/kicad-mcp-pro/commit/11a4a4d10ebff4a4b3bed83e4f71cc44ce197b1a))
* **footprint:** documentation-layer completeness check ([#201](https://github.com/oaslananka/kicad-mcp-pro/issues/201)) ([#227](https://github.com/oaslananka/kicad-mcp-pro/issues/227)) ([6d3d3a2](https://github.com/oaslananka/kicad-mcp-pro/commit/6d3d3a288fe95a98b3ab769a1c7fb15b79574ac8))
* **footprint:** embed IPC-7351 density in generated footprints ([#201](https://github.com/oaslananka/kicad-mcp-pro/issues/201)) ([#228](https://github.com/oaslananka/kicad-mcp-pro/issues/228)) ([2303c20](https://github.com/oaslananka/kicad-mcp-pro/commit/2303c20f562dd83e037ba26f0a28d2e2ca08aaaa))
* **footprint:** pad-count vs package-name cross-check ([#201](https://github.com/oaslananka/kicad-mcp-pro/issues/201)) ([#226](https://github.com/oaslananka/kicad-mcp-pro/issues/226)) ([32c54c9](https://github.com/oaslananka/kicad-mcp-pro/commit/32c54c9b3d4732ca97dba1e0727184a0de00e88e))
* harden tool contracts and operating mode coverage ([5e67cfc](https://github.com/oaslananka/kicad-mcp-pro/commit/5e67cfcaf4d49052149f1cdb99dbd994302f3de1))
* high-speed channel insertion-loss / eye analysis via ngspice (P3-T3) ([e3f3778](https://github.com/oaslananka/kicad-mcp-pro/commit/e3f377833a73267c253773c8d800438c7864cf2e))
* honest FreeRouting manual-step handling and headless DSN attempt (P1-T7, K1) ([e0154f5](https://github.com/oaslananka/kicad-mcp-pro/commit/e0154f572b51ab23973d631187dff3a493433420))
* implement schematic manipulation tools and configuration management for KiCad MCP server ([fd802b5](https://github.com/oaslananka/kicad-mcp-pro/commit/fd802b58a7f8fa0be2117431e612b1ac37df82fa))
* initial migration from kicad-studio-kit monorepo ([#1](https://github.com/oaslananka/kicad-mcp-pro/issues/1)) ([be9b16f](https://github.com/oaslananka/kicad-mcp-pro/commit/be9b16f33aaea94fbea525edd173a93a7e3e5012))
* IPC-2221 current-density fusing + honest distributed-PDN labeling (P3-T2) ([4e278d8](https://github.com/oaslananka/kicad-mcp-pro/commit/4e278d8f8bad3decb02de826ee92df983f905783))
* IPC-7351B footprint validation hard-gate for chip packages (P4-T3) ([6db8e46](https://github.com/oaslananka/kicad-mcp-pro/commit/6db8e461b9555acc425c30364c954ded64872a35))
* **ir:** semantic EDA intermediate representation — data model, KiCad → IR parser, lint, diff, and MCP tool ([#199](https://github.com/oaslananka/kicad-mcp-pro/issues/199)) ([0f4d93a](https://github.com/oaslananka/kicad-mcp-pro/commit/0f4d93a072a6eb01e5b7937cbd8786aff69da313))
* **library:** enrich component intelligence with lifecycle, RoHS, datasheet URL, and filters ([#200](https://github.com/oaslananka/kicad-mcp-pro/issues/200)) ([74dd089](https://github.com/oaslananka/kicad-mcp-pro/commit/74dd089a19909bb41b579cd558c536cfdd1c16de))
* **library:** lib_certify_footprint MCP tool surfacing [#201](https://github.com/oaslananka/kicad-mcp-pro/issues/201) checks ([#201](https://github.com/oaslananka/kicad-mcp-pro/issues/201)) ([#229](https://github.com/oaslananka/kicad-mcp-pro/issues/229)) ([cbf464e](https://github.com/oaslananka/kicad-mcp-pro/commit/cbf464eb0207cccaf2c27e135be3efe776d353be))
* live Mouser keyword-search client completes the distributor trio (P4-T3) ([ee613ae](https://github.com/oaslananka/kicad-mcp-pro/commit/ee613ae712923d280667892fb882bfc99fbf178b))
* manufacturing sign-off report binding requirements to checks (P5-T3) ([de3c500](https://github.com/oaslananka/kicad-mcp-pro/commit/de3c500fdecbd4b451876af93608485e5cfec1c9))
* **mcp:** protocol contract tests, progress/cancellation tests, and output-schema evolution policy ([#209](https://github.com/oaslananka/kicad-mcp-pro/issues/209)) ([bb19e5f](https://github.com/oaslananka/kicad-mcp-pro/commit/bb19e5f36ff5eaee273323b1a01ba33b2609e14a))
* Nexar lifecycle/RoHS sourcing data + actionable quota error (P4-T3) ([f6b98c7](https://github.com/oaslananka/kicad-mcp-pro/commit/f6b98c7ddc9941c3bb5ea259d005efec67db7adc))
* parity coverage-regression gate, baseline, and README badge (P5-T6) ([b02eebe](https://github.com/oaslananka/kicad-mcp-pro/commit/b02eebe0400c7457de1d49a633114dd934cd21bf))
* PDN + thermal solver-adapter seams with honest method labeling (P3-T2/T4 seams) ([8d3af87](https://github.com/oaslananka/kicad-mcp-pro/commit/8d3af879ee02197c6d87f952d7caf7b449502a9c))
* **placement,manufacturing,compat:** placement critic, release evidence bundle, KiCad 11 IPC seam ([#203](https://github.com/oaslananka/kicad-mcp-pro/issues/203), [#208](https://github.com/oaslananka/kicad-mcp-pro/issues/208), [#192](https://github.com/oaslananka/kicad-mcp-pro/issues/192)) ([44b1401](https://github.com/oaslananka/kicad-mcp-pro/commit/44b1401b88142a3a8f11843b17785af7f87bc54d))
* publish protocol-schemas as public npm package ([f09a57e](https://github.com/oaslananka/kicad-mcp-pro/commit/f09a57ebedeab9a28c5bab6f34052baf1a4aed49))
* rate-limit the bridge daemon against floods and pairing brute force (P5-T5, K8) ([1fecc9d](https://github.com/oaslananka/kicad-mcp-pro/commit/1fecc9d5ebb009db87091daf6828cba82fca3624))
* real DigiKey Product Information (v4) client (P4-T3) ([b9b36d4](https://github.com/oaslananka/kicad-mcp-pro/commit/b9b36d43880ddacd2691ab3c655b1ee401c9c8ae))
* real Nexar Supply client + .env credential loading (P4-T3) ([d797759](https://github.com/oaslananka/kicad-mcp-pro/commit/d797759413c1de9a43c5fc2e306a9ca2d4edac4b))
* real PASS/WARN/FAIL verdicts for SI gates (P1-T3, K2) ([915c752](https://github.com/oaslananka/kicad-mcp-pro/commit/915c752dd900c2388750f6c53924829d826d0ada))
* real task cancellation + execution timeout in the Tasks layer (P5-T5) ([c1f96cb](https://github.com/oaslananka/kicad-mcp-pro/commit/c1f96cbcabeb879007b37dd5e186a54f76064e13))
* round-trip-safe schematic edit primitive with corruption guard (P2-T1/T2, K5/K6) ([2e1dbf6](https://github.com/oaslananka/kicad-mcp-pro/commit/2e1dbf66f44e2e687743ea5075d43e531eeffd70))
* **routing:** close FreeRouting loop with headless SES apply, add generate_board_constraints ([#204](https://github.com/oaslananka/kicad-mcp-pro/issues/204), [#202](https://github.com/oaslananka/kicad-mcp-pro/issues/202)) ([a2f3722](https://github.com/oaslananka/kicad-mcp-pro/commit/a2f37220fa165d19b2c11b1a213262ad03ac5996))
* **routing:** make route_autoroute_freerouting task-aware ([7d389cd](https://github.com/oaslananka/kicad-mcp-pro/commit/7d389cda02f75a363b2aefd9c6ac2ada3bdc9561))
* **schematic-rules:** Ethernet diff-pair rule pack ([#205](https://github.com/oaslananka/kicad-mcp-pro/issues/205)) ([#223](https://github.com/oaslananka/kicad-mcp-pro/issues/223)) ([f54f985](https://github.com/oaslananka/kicad-mcp-pro/commit/f54f985c418d016a71144dad7cdfc76eb8e0e0d3))
* **schematic-rules:** external-port ESD/TVS/protection rule pack ([#205](https://github.com/oaslananka/kicad-mcp-pro/issues/205)) ([#230](https://github.com/oaslananka/kicad-mcp-pro/issues/230)) ([9af9970](https://github.com/oaslananka/kicad-mcp-pro/commit/9af99706dab486f788b12e0f518063edb9d4e072))
* **schematic-rules:** flag conflicting supply rails on one net ([#197](https://github.com/oaslananka/kicad-mcp-pro/issues/197)) ([#219](https://github.com/oaslananka/kicad-mcp-pro/issues/219)) ([148124b](https://github.com/oaslananka/kicad-mcp-pro/commit/148124b6019060ff80de84c8c09399fc6d10ffe1))
* **schematic-rules:** SMPS (switching-regulator) rule pack ([#205](https://github.com/oaslananka/kicad-mcp-pro/issues/205)) ([#224](https://github.com/oaslananka/kicad-mcp-pro/issues/224)) ([4d45a4e](https://github.com/oaslananka/kicad-mcp-pro/commit/4d45a4e5dfdad5ef4b14e30bdf50322d035ab0ab))
* **schematic-rules:** USB domain rule pack (diff-pair + USB-C CC) ([#205](https://github.com/oaslananka/kicad-mcp-pro/issues/205)) ([#222](https://github.com/oaslananka/kicad-mcp-pro/issues/222)) ([476fa59](https://github.com/oaslananka/kicad-mcp-pro/commit/476fa596140a0c63967ba9205caccc85956f1956))
* **schematic:** reject duplicate-UUID writes ([#216](https://github.com/oaslananka/kicad-mcp-pro/issues/216)) ([430f220](https://github.com/oaslananka/kicad-mcp-pro/commit/430f220d7a82b41fafe4f0800831a01725828670))
* **schematic:** report native Populate/DNP status ([#186](https://github.com/oaslananka/kicad-mcp-pro/issues/186)) ([#215](https://github.com/oaslananka/kicad-mcp-pro/issues/215)) ([5cec47a](https://github.com/oaslananka/kicad-mcp-pro/commit/5cec47a50e6c081048ff5840de30d92ab0f83add))
* selective re-validation after edit completes first-class edit mode (P4-T4) ([#88](https://github.com/oaslananka/kicad-mcp-pro/issues/88)) ([d827523](https://github.com/oaslananka/kicad-mcp-pro/commit/d82752362b9924b54868a778a457f1ceed803a4e))
* **server:** wire MCP Tasks protocol handlers (get/list/cancel/get_payload) ([182e676](https://github.com/oaslananka/kicad-mcp-pro/commit/182e67633fdcc943ed9e4b1520338ae10f34e0e0))
* structural IPC error classification + restart cache invalidation (P5-T5) ([bdb7cb4](https://github.com/oaslananka/kicad-mcp-pro/commit/bdb7cb4d87727f879b9367c3520c3e8b6e70943f))
* structured verdict payloads for high-traffic gate tools (P1-T4) ([ee3c21a](https://github.com/oaslananka/kicad-mcp-pro/commit/ee3c21a6b2b27f6954a7530b26635330169351ac))
* **visual:** closed-loop visual verification and diff ([#207](https://github.com/oaslananka/kicad-mcp-pro/issues/207)) ([6caf0cd](https://github.com/oaslananka/kicad-mcp-pro/commit/6caf0cd48c5609a5dcaa405bf32d76f9145a325e))


### Bug Fixes

* add errors='replace' to subprocess.run for Turkish Windows encoding ([#21](https://github.com/oaslananka/kicad-mcp-pro/issues/21)) ([911d307](https://github.com/oaslananka/kicad-mcp-pro/commit/911d307d9cacfd48a4c0c5a996d7147b74227911))
* add repository.url for npm provenance verification ([42045f5](https://github.com/oaslananka/kicad-mcp-pro/commit/42045f5d35404c22c3023806c1714e768ba4f1f0))
* address code-review feedback on merged [#167](https://github.com/oaslananka/kicad-mcp-pro/issues/167) ([#172](https://github.com/oaslananka/kicad-mcp-pro/issues/172)) ([3bf7bb3](https://github.com/oaslananka/kicad-mcp-pro/commit/3bf7bb3d8e9a498a2f8292d737926a946056f50e))
* address issues [#56](https://github.com/oaslananka/kicad-mcp-pro/issues/56), [#57](https://github.com/oaslananka/kicad-mcp-pro/issues/57), [#61](https://github.com/oaslananka/kicad-mcp-pro/issues/61) (pagination, DNP test, canary extension) ([1d4e7b3](https://github.com/oaslananka/kicad-mcp-pro/commit/1d4e7b39fe059b8dc2b89d4a1f0acf22cdeedeeb))
* address review feedback - dru.py IndexError guard, schematic O(N^2) optimization ([5f74011](https://github.com/oaslananka/kicad-mcp-pro/commit/5f74011ea1a85e50dd27d020ec2cffe369eba443))
* align main ruleset with real CI check names + guard (P5-T4) ([f23ac33](https://github.com/oaslananka/kicad-mcp-pro/commit/f23ac3328f6b58a5013d59d1ad097f74ca48aac2))
* avoid generic regulator contract false matches ([0b91796](https://github.com/oaslananka/kicad-mcp-pro/commit/0b91796101fdbe8366176a93ff333f0be8271fee))
* bump compatibility.yaml and README version to 3.7.3 ([f71149e](https://github.com/oaslananka/kicad-mcp-pro/commit/f71149ed69e720f2b5c0a64552150bf938c8f9a4))
* bump compatibility.yaml version from 3.9.1 to 3.9.2 ([a9ef4ff](https://github.com/oaslananka/kicad-mcp-pro/commit/a9ef4ff2d85b0862b69f77812910a81450d88426))
* bump hardcoded version references 3.8.0 -&gt; 3.9.0 ([7f15c44](https://github.com/oaslananka/kicad-mcp-pro/commit/7f15c44c244d863ba0df4e099c3d8212c8f447ff))
* bump hardcoded version refs from 3.9.1 to 3.9.2 in tests, dashboard, compatibility, README ([40a080b](https://github.com/oaslananka/kicad-mcp-pro/commit/40a080b1b3251d0fce46e621be5a4808731fc18e))
* bump playwright e2e test version assertion v3.9.1 -&gt; v3.9.2 ([28ffa0a](https://github.com/oaslananka/kicad-mcp-pro/commit/28ffa0a49453848cc1d68945fe1941f2fe540a05))
* **capabilities:** classify lib_certify_footprint as a READ tool ([#233](https://github.com/oaslananka/kicad-mcp-pro/issues/233)) ([ee98c5b](https://github.com/oaslananka/kicad-mcp-pro/commit/ee98c5be1f49e525effa071c3b0e3ddcc841199e))
* **chatgpt-app:** add path-traversal guards, XSS escaping, and rate limiting ([0084de5](https://github.com/oaslananka/kicad-mcp-pro/commit/0084de587e8639a50caebde230e2ac35c165bcaa))
* **ci:** repair container build hash-pinning and patch starlette CVE-2026-54283 ([023ee30](https://github.com/oaslananka/kicad-mcp-pro/commit/023ee30dc25dc4c015f8f981a3baa4a0b89f5c3d))
* **ci:** resolve all workflow issues found in CI/CD audit ([7778fde](https://github.com/oaslananka/kicad-mcp-pro/commit/7778fdec94f215a8ba5f90a265a2c3329e9f5841))
* **ci:** update sync_mcp_metadata.py source with correct descriptions and empty remotes ([9889890](https://github.com/oaslananka/kicad-mcp-pro/commit/98898905e95a0a0a4c626d3d390348c5247ba94c))
* clear vertical pin terminals from symbol text ([7b3bec0](https://github.com/oaslananka/kicad-mcp-pro/commit/7b3bec06b89700dfb30a6985e0b9b7a556331be4))
* correct Specctra SES coordinate scale (1 mm = 1000 units, not 10000) ([#92](https://github.com/oaslananka/kicad-mcp-pro/issues/92)) ([565a020](https://github.com/oaslananka/kicad-mcp-pro/commit/565a02030d68cdb2b0bcddd325f5f5a1014ef66f))
* disable Dependabot (Renovate handles updates), fix macOS benchmark flake ([2ed47a2](https://github.com/oaslananka/kicad-mcp-pro/commit/2ed47a248f685a858d9c5fc449bfeff8073f32d7))
* discover symbol/footprint libraries via sym-/fp-lib-table ([#78](https://github.com/oaslananka/kicad-mcp-pro/issues/78)) ([#90](https://github.com/oaslananka/kicad-mcp-pro/issues/90)) ([72fce79](https://github.com/oaslananka/kicad-mcp-pro/commit/72fce791eaf87e48255807799a19595923c34d8a))
* docker tag pattern, sync versions, add branch protection, cleanup ([#14](https://github.com/oaslananka/kicad-mcp-pro/issues/14)) ([1ba09db](https://github.com/oaslananka/kicad-mcp-pro/commit/1ba09dbeb1cccaacaca94e5d3559d79c4b117297))
* **docs:** add deploy job guard for pull_request events ([bf815ff](https://github.com/oaslananka/kicad-mcp-pro/commit/bf815ffeedcd0547eaa3c0ca6322d3dc5c5e1b8f))
* **docs:** repair broken links causing mkdocs --strict build failure ([ab7c7d5](https://github.com/oaslananka/kicad-mcp-pro/commit/ab7c7d5d8b0bd128afae508edc2a6beafb58a233))
* **docs:** update configure-pages and deploy-pages to latest pinned SHAs ([c8b2143](https://github.com/oaslananka/kicad-mcp-pro/commit/c8b2143712f999e22951c98a3aba390feb780023))
* **docs:** use --extra dev not --group dev for mkdocs deps ([617c428](https://github.com/oaslananka/kicad-mcp-pro/commit/617c428758481834986fe79ab26e6d7c1b311db9))
* **docs:** use python -m mkdocs for reliable binary discovery ([3acb5e2](https://github.com/oaslananka/kicad-mcp-pro/commit/3acb5e2e9cb4e61752bc89545688edd03204dd4c))
* **e2e:** bump version assertion in E2E tests to 3.9.0 ([e90c410](https://github.com/oaslananka/kicad-mcp-pro/commit/e90c410c74c94e2d4a2506c0b27462c8127afab9))
* guard watch and _run_with_watch params against leaked OptionInfo objects ([bef4a06](https://github.com/oaslananka/kicad-mcp-pro/commit/bef4a064dd7a6ef58d3d2acbca9a9d82f529a53d))
* **gui-release:** upload only installer assets ([20c76c6](https://github.com/oaslananka/kicad-mcp-pro/commit/20c76c657a41d71d8113bbfefae2b32063be0ebe))
* **gui:** add checkout step to create-release for gh run download ([2575cc3](https://github.com/oaslananka/kicad-mcp-pro/commit/2575cc3abd6d0f3be36f11cc91e707b76f8acb3a))
* **gui:** disable updater signing, fix macOS universal target ([aab53aa](https://github.com/oaslananka/kicad-mcp-pro/commit/aab53aa1cdefdc4bb22b2b7e50c8f41dd8211268))
* **gui:** pin a working backend version and stop the startup timeout from failing on cold installs ([#97](https://github.com/oaslananka/kicad-mcp-pro/issues/97)) ([8d15056](https://github.com/oaslananka/kicad-mcp-pro/commit/8d15056d032484cd9683f2d9b244758cb907075d))
* **gui:** restore Rust quality gates ([0345b9c](https://github.com/oaslananka/kicad-mcp-pro/commit/0345b9ced9a1f6b04c1a0f122060ec17e5a23cea))
* **gui:** skip codesigning on macOS (no Apple cert) ([e311062](https://github.com/oaslananka/kicad-mcp-pro/commit/e3110623e31b002a4737fa85ee876087a1c34ef1))
* handle partial document availability in kicad_get_version ([41e031a](https://github.com/oaslananka/kicad-mcp-pro/commit/41e031a37428c259fc7d7981a2a32fe2ee5eb934))
* handle scoped tarball name mismatch in verify-npm-release, make publish idempotent ([#5](https://github.com/oaslananka/kicad-mcp-pro/issues/5)) ([6e8f09b](https://github.com/oaslananka/kicad-mcp-pro/commit/6e8f09b92fdae9ab0cd6f2a97ad2df26ccc2c731))
* harden ChatGPT app server ([#182](https://github.com/oaslananka/kicad-mcp-pro/issues/182)) ([c5f6368](https://github.com/oaslananka/kicad-mcp-pro/commit/c5f6368bfa33fa8034d28fa3cf36c208d8c37fd1))
* ignore explicit no-connect pins in connectivity gate ([cbaefaf](https://github.com/oaslananka/kicad-mcp-pro/commit/cbaefafef8ee97f29566c14b5a8f4a5196713889))
* ignore informational gate metrics in findings ([3f3f197](https://github.com/oaslananka/kicad-mcp-pro/commit/3f3f19779d17f0ec475867cd042b61e6617eb366))
* keep dense pin label terminals on natural rows ([3c2f400](https://github.com/oaslananka/kicad-mcp-pro/commit/3c2f400feecac7f24f50c521c7e66355d163e020))
* KiCad 10 bugs, version gating, DRU parser, and KiCad 11 paths ([8e60880](https://github.com/oaslananka/kicad-mcp-pro/commit/8e60880830ad3ccdd2f4d050ecb7fda0b29760be))
* KiCad 10 bugs, version gating, DRU parser, KiCad 11 paths ([3143874](https://github.com/oaslananka/kicad-mcp-pro/commit/3143874f4d4f3cf640d1e455532055694da402ac))
* KiCad 10 bugs, version gating, DRU parser, KiCad 11 paths ([3143874](https://github.com/oaslananka/kicad-mcp-pro/commit/3143874f4d4f3cf640d1e455532055694da402ac))
* KiCad IPC lifecycle — TTL cache, exponential backoff, IpcDisconnectedError ([cd930c7](https://github.com/oaslananka/kicad-mcp-pro/commit/cd930c7997e1ea727330b4ac12fdea427e0b9b58)), closes [#42](https://github.com/oaslananka/kicad-mcp-pro/issues/42)
* **lint:** resolve all 49 ruff lint errors (unused vars, long lines, missing annotations, undefined name) ([4965355](https://github.com/oaslananka/kicad-mcp-pro/commit/4965355263f25b2120e94584122bb7f13539489f))
* load CLI on Typer versions without the vendored _click module ([#105](https://github.com/oaslananka/kicad-mcp-pro/issues/105)) ([5dc2b9f](https://github.com/oaslananka/kicad-mcp-pro/commit/5dc2b9f9669b98875a6a448c40ef6d96fae023b3))
* move importlib.util import to top of tray.py to fix ruff E402 ([8f3c230](https://github.com/oaslananka/kicad-mcp-pro/commit/8f3c23012c55c768cbbcc591caaafe625c1af230))
* pass NPM_TOKEN as NODE_AUTH_TOKEN for publish ([48a27fa](https://github.com/oaslananka/kicad-mcp-pro/commit/48a27fa4e5f26bf276076962446c150ccb22f4ec))
* preserve schematic paper size on build ([8cbecf6](https://github.com/oaslananka/kicad-mcp-pro/commit/8cbecf680dc598e52003419e3e14c7013615a5d2))
* preserve unsnapped power symbol coordinates ([b10794d](https://github.com/oaslananka/kicad-mcp-pro/commit/b10794ddfb7ca68b5153b45f975126f5c89f7623))
* **protocol-schemas:** export package.json for require.resolve consumers ([e4c6f6f](https://github.com/oaslananka/kicad-mcp-pro/commit/e4c6f6f75c70ea63eec5fd55063fcdc913e7ac94))
* **release:** add kicad-mcp-gui to linked-versions + fix GUI release pipeline ([a40fc13](https://github.com/oaslananka/kicad-mcp-pro/commit/a40fc1308c4d5bb739f42f26f9e4b5f153a00b10))
* **release:** set group-pull-request-title-pattern to include version ([784aea4](https://github.com/oaslananka/kicad-mcp-pro/commit/784aea49831f2347cbcbb3729bd232824790347d))
* remove invalid subfolder '.' from server.json ([#20](https://github.com/oaslananka/kicad-mcp-pro/issues/20)) ([b335546](https://github.com/oaslananka/kicad-mcp-pro/commit/b335546fa3e1a7f5e07fb7295327ed162c48c914))
* remove structuredContent from error CallToolResult to avoid IPC schema validation error ([12a4982](https://github.com/oaslananka/kicad-mcp-pro/commit/12a4982a60aae9dfbc7f0ee25aeeab9d89e5fdfc))
* resolve 15 pre-existing schematic integration test failures ([f298b5a](https://github.com/oaslananka/kicad-mcp-pro/commit/f298b5a2580f12f19f16442c2bd7fc3818d5d133))
* resolve all 15 audit issues from TEMP audit ([48dec8c](https://github.com/oaslananka/kicad-mcp-pro/commit/48dec8c61e2452f71eb53cf07459fca16307166b))
* resolve CI failures - README version marker mismatch and ruff 0.15.10 macOS crash ([059c78b](https://github.com/oaslananka/kicad-mcp-pro/commit/059c78bd9b3a665650e02384263109a2925947c8))
* resolve ci lint failure in schematic render error path ([88d3a52](https://github.com/oaslananka/kicad-mcp-pro/commit/88d3a52d7d6d061c2f2c92cc2c4d1389cf5015f5))
* resolve mypy type errors in _task_manager attr and get_result_text ([c31b940](https://github.com/oaslananka/kicad-mcp-pro/commit/c31b940d27b035d9c86c62f7277d8b5365668e85))
* resolve mypy type errors in tray.py and routes.py ([70dd6bf](https://github.com/oaslananka/kicad-mcp-pro/commit/70dd6bf1dc0ef411aa53da34a240004498465b2b))
* restore release readiness baseline ([bc08eca](https://github.com/oaslananka/kicad-mcp-pro/commit/bc08eca753a32da76355ad1c1fb20a8ddcceb6b2)), closes [#6](https://github.com/oaslananka/kicad-mcp-pro/issues/6)
* ruff format for 4 files (net_analysis.py, test_project_embedded_files.py, test_validation_tools.py, test_variants_extended.py) ([4095167](https://github.com/oaslananka/kicad-mcp-pro/commit/409516783d1f2648c66a1c85be8f3706c567252a))
* satisfy typecheck in capability parity and schematic tools ([4c1d8b4](https://github.com/oaslananka/kicad-mcp-pro/commit/4c1d8b4802ace1d0c1fdd5f964ef61b3e3c399c3))
* **server.json:** correct default port from 8090 to 3334 ([cbaab66](https://github.com/oaslananka/kicad-mcp-pro/commit/cbaab666c9f8aa11ec079b85127af522df9951ce))
* silence mypy no-redef on the typer/click fallback import ([#106](https://github.com/oaslananka/kicad-mcp-pro/issues/106)) ([6e51411](https://github.com/oaslananka/kicad-mcp-pro/commit/6e514112c1484a865836fdf7c0a49afc422dc1dd))
* support pin labels on power symbols ([#185](https://github.com/oaslananka/kicad-mcp-pro/issues/185)) ([291bf62](https://github.com/oaslananka/kicad-mcp-pro/commit/291bf62f40cfb6b1849db954a1193442267e7de5))
* surface partially-unresolved nets in sch_build_circuit result (P2-T4) ([b046f86](https://github.com/oaslananka/kicad-mcp-pro/commit/b046f866ac55f16fe682920b1e84e9df38755f75))
* sync embedded COMPATIBILITY_MATRIX version to 3.7.3 ([2b662bb](https://github.com/oaslananka/kicad-mcp-pro/commit/2b662bb5078b09f896a682d64b29a75f42c88a03))
* sync GUI app version in tauri.conf.json and auto-bump it on release ([#98](https://github.com/oaslananka/kicad-mcp-pro/issues/98)) ([5c0b6b5](https://github.com/oaslananka/kicad-mcp-pro/commit/5c0b6b563bc3c97fd77676dec1f6c9984e6a1ff8))
* sync MCP metadata generator with server.json to fix CI metadata check ([1cf031d](https://github.com/oaslananka/kicad-mcp-pro/commit/1cf031dbd214f97fc2b860b1ad2897a62d71df9a))
* sync server.json metadata after dashboard code changes ([3a37425](https://github.com/oaslananka/kicad-mcp-pro/commit/3a37425cb8d4330f48e8431fdfbb50e30be6961d))
* sync tauri.conf.json version to 3.12.0 ([#102](https://github.com/oaslananka/kicad-mcp-pro/issues/102)) ([90add7a](https://github.com/oaslananka/kicad-mcp-pro/commit/90add7a47e30fa83ac6a984332573a657d5511e1))
* sync version to 3.7.5 in __init__.py and compatibility.py ([9c3c389](https://github.com/oaslananka/kicad-mcp-pro/commit/9c3c38901ce4f764896aa8078d9b59dcc47ccc42))
* **tauri:** disable compression feature to exclude brotli, fixing Allocator trait conflict ([6503444](https://github.com/oaslananka/kicad-mcp-pro/commit/650344402e33b4d31ae75cee5c3bf678ab7f951d))
* **tauri:** force alloc-no-stdlib v3.0.0 via patch to fix Rust 1.85+ Allocator conflict ([e3ebb71](https://github.com/oaslananka/kicad-mcp-pro/commit/e3ebb71d6f3fcb170b1302f1dc8eb45e415a5407))
* **tauri:** pin Rust 1.84 via rust-toolchain.toml for brotli allocator compatibility ([28f5443](https://github.com/oaslananka/kicad-mcp-pro/commit/28f5443ef47e9e2f87c7d2f9e02851af8f2fd783))
* **tests:** fix 3 integration test failures (visual diff alpha channel, router orphans, toolsets drift, snapshot) ([4f89829](https://github.com/oaslananka/kicad-mcp-pro/commit/4f898297e4a8e3d65e79ead7bcd61bcd7ce29452))
* **tests:** resolve 2 unit test failures in test_circuit_ir (pin metadata sch_dir fallback, relax connection assertion) ([658d0c4](https://github.com/oaslananka/kicad-mcp-pro/commit/658d0c4b02328379e6b77048b937c3cb4ae039f6))
* **tests:** update kicad 9.x removal assertion to 3.9.0 after compatibility.yaml change ([2a048cf](https://github.com/oaslananka/kicad-mcp-pro/commit/2a048cfc9ded6dcec15d8393eae0f1295553fdc9))
* three CI test failures (cli missing binary, footprint 3d dir, Dockerfile UV_VERSION) ([c2512da](https://github.com/oaslananka/kicad-mcp-pro/commit/c2512daded1d369e11aac7805ca44f1123a79f47))
* **typecheck:** resolve 12 mypy errors across 4 files (placement_rules, schematic, routing, ir) ([9d038d6](https://github.com/oaslananka/kicad-mcp-pro/commit/9d038d608db7a87b9b2da953f3505dde6d1fd96f))
* **typecheck:** resolve 7 mypy strict errors in server.py ([dacca41](https://github.com/oaslananka/kicad-mcp-pro/commit/dacca4133880ac4d2ab95cb81a1d2e248b504350))
* update stale 3.8.0 version references to 3.9.0 ([505bdfd](https://github.com/oaslananka/kicad-mcp-pro/commit/505bdfda3f84c0ece8a252d2eb0f40eca0bcecdf))
* use power symbols for pin label power terminals ([c2fb17b](https://github.com/oaslananka/kicad-mcp-pro/commit/c2fb17b738cbe8bffb2ca8f4127b1516cbdaee22))
* warn on checkout version drift in doctor ([59a54f8](https://github.com/oaslananka/kicad-mcp-pro/commit/59a54f8de43f3593eff60ce3b12da28aa91955ea))
* **watch:** start server in subprocess, kill and respawn on changes ([26473f2](https://github.com/oaslananka/kicad-mcp-pro/commit/26473f21fc2213590108d438c3afd3911437ddca))
* **workflows:** add actions:read permission to scorecard and codeql ([9a973d4](https://github.com/oaslananka/kicad-mcp-pro/commit/9a973d48768542969cf4af14cc9c854dadf49488))
* **workflows:** add GITHUB_TOKEN to release-please and scorecard ([5c51bc3](https://github.com/oaslananka/kicad-mcp-pro/commit/5c51bc3413d7d1e49eef6ffa52b4b250683d9359))
* **workflows:** pass GITHUB_TOKEN explicitly to CodeQL init and analyze steps ([3bc4083](https://github.com/oaslananka/kicad-mcp-pro/commit/3bc408363854e31f66e725054c3007201ce3ffca))
* **workflows:** remove explicit token parameter in CodeQL steps ([e2913b4](https://github.com/oaslananka/kicad-mcp-pro/commit/e2913b43f423f7a3a7e81256edae865948ff78db))
* **workflows:** run CodeQL matrix jobs sequentially to avoid token rate limits ([d3e308c](https://github.com/oaslananka/kicad-mcp-pro/commit/d3e308c04a805cd26003c192b9b8b4f4c443abb6))
* **workflows:** update docs actions for Node 24 ([af7b849](https://github.com/oaslananka/kicad-mcp-pro/commit/af7b849ae8336c7a78e6a1d1fcb202b59eda01ef))
* **workflows:** update docs actions for Node 24 ([f4c80fb](https://github.com/oaslananka/kicad-mcp-pro/commit/f4c80fbc9b09b5ffdb5e8ed5f58242f586bb405d))


### Documentation

* add centered hero tagline and quick links to README ([#104](https://github.com/oaslananka/kicad-mcp-pro/issues/104)) ([9b680b5](https://github.com/oaslananka/kicad-mcp-pro/commit/9b680b53ae037797ffa5f8434048fa2577d08cdd))
* add MCP client guides for Cline, Windsurf, Continue, and Zed ([#96](https://github.com/oaslananka/kicad-mcp-pro/issues/96)) ([102f662](https://github.com/oaslananka/kicad-mcp-pro/commit/102f662f1d43393a0be0524c96d16c48482676ba))
* add PyPI, npm, CI, license, scorecard badges to README ([#30](https://github.com/oaslananka/kicad-mcp-pro/issues/30)) ([22564f7](https://github.com/oaslananka/kicad-mcp-pro/commit/22564f7ea7dee04e1dd6f0e7368a3be770ff6473))
* add root ARCHITECTURE.md and link from README (P0-T1) ([0b231f6](https://github.com/oaslananka/kicad-mcp-pro/commit/0b231f60bc13db4ae8afa851ba85662c6e795724))
* add synced error-code catalog and consolidate install docs (P1-T8) ([d2497a8](https://github.com/oaslananka/kicad-mcp-pro/commit/d2497a87bbe15ae4aff25bd5d4c9025dda667a2e))
* bus-factor governance — succession, continuity, tool on-ramp (P5-T1) ([a2e243c](https://github.com/oaslananka/kicad-mcp-pro/commit/a2e243cce78ce59bd94d43eeb05a3b73b43fbada))
* center README badges and show total downloads ([#103](https://github.com/oaslananka/kicad-mcp-pro/issues/103)) ([b7eeb7e](https://github.com/oaslananka/kicad-mcp-pro/commit/b7eeb7e5b4833c8a200012385560dd89b9ac8990))
* **changelog:** document audit remediation ([3cf7370](https://github.com/oaslananka/kicad-mcp-pro/commit/3cf7370a36cb770c1d173a314b937f862e42bc14))
* doc-code honesty pass for footprints, sourcing, and analysis (P1-T6, K10/K4) ([4e1a5e9](https://github.com/oaslananka/kicad-mcp-pro/commit/4e1a5e9a4057f1864f6f1425f3cc6cde799e570a))
* document SERVER_INITIALIZING in the error catalog (fix sync test) ([847e7e6](https://github.com/oaslananka/kicad-mcp-pro/commit/847e7e6b819b85702e6c4e5d67c895fad31d5314))
* fix broken references to deleted files (mcp.json, PUBLIC_LISTING.md, Dockerfile.kicad10) ([5166714](https://github.com/oaslananka/kicad-mcp-pro/commit/5166714b116a047a5e0a3562329761d7df4191d2))
* fix CLI command examples ([e76c79e](https://github.com/oaslananka/kicad-mcp-pro/commit/e76c79eba0f12a7830ae3ac471b9946472934e7d))
* group mkdocs navigation by purpose ([d78923e](https://github.com/oaslananka/kicad-mcp-pro/commit/d78923eb5091aa9a4c5fcebe15802db7cc256ed0))
* organize documentation landing page ([4af54b9](https://github.com/oaslananka/kicad-mcp-pro/commit/4af54b9fc29c757ad9f5c9e48065059a122946d6))
* **readme:** organize badges and project identity ([8328168](https://github.com/oaslananka/kicad-mcp-pro/commit/832816892f55539f5a635205842eab49b0dff327))
* **readme:** point telemetry note to privacy docs ([5ebef49](https://github.com/oaslananka/kicad-mcp-pro/commit/5ebef49ab835a2f5f1c872fd4d924bece567d59d))
* regenerate tool catalog (311-&gt;314) for schematic label tools ([b887175](https://github.com/oaslananka/kicad-mcp-pro/commit/b88717569a32c63f5db665e345e708ab183bdaa1))
* regenerate tool catalog for P1-T7 routing summary changes ([6e5d910](https://github.com/oaslananka/kicad-mcp-pro/commit/6e5d910c329e028f9730c1a793dad478982d9ff2))
* remove obsolete release setup and add contributor guide ([66a4ed1](https://github.com/oaslananka/kicad-mcp-pro/commit/66a4ed1ff3d10f9b2f8af421c1f9476641dbd15b))
* **security:** rigorous threat model with verified CLI-injection/path controls (P5-T2, K8) ([b075b44](https://github.com/oaslananka/kicad-mcp-pro/commit/b075b446ef2eb8d561aaee3e3f1b4fd07ade1e13))
* sync tools-reference after pcb_export_stats profile update ([683ad46](https://github.com/oaslananka/kicad-mcp-pro/commit/683ad46bd1e3cf07fa56f92b63b5dcc3d92357bb))
* sync tools-reference to 270 tools (regenerated) ([#64](https://github.com/oaslananka/kicad-mcp-pro/issues/64)) ([3275791](https://github.com/oaslananka/kicad-mcp-pro/commit/3275791a99231b36b962010125ea31c4e3ce814b))
* tidy README badges and add PyPI/npm download badges ([#100](https://github.com/oaslananka/kicad-mcp-pro/issues/100)) ([29ab016](https://github.com/oaslananka/kicad-mcp-pro/commit/29ab0164b8fcab2ab1dd669073e905df10c29768))
* turn manufacturing-export skeleton into a real sourcing-to-signoff guide ([daba9e3](https://github.com/oaslananka/kicad-mcp-pro/commit/daba9e3372e601a0c5d19de3b6f1e6c43840b24c))
* unpin version from README install/transport examples ([#94](https://github.com/oaslananka/kicad-mcp-pro/issues/94)) ([d4d6955](https://github.com/oaslananka/kicad-mcp-pro/commit/d4d6955f8968a3c7c785c929dd91d2d4f8e38bb8))

## [3.15.0](https://github.com/oaslananka/kicad-mcp-pro/compare/v3.14.1...v3.15.0) (2026-06-27)

### Features

* **placement:** constraint-driven placement critic with 4 rules (PLR-001–PLR-004): decap distance, crystal distance, SMPS hot-loop area, analog/digital separation (#203)
* **manufacturing:** `mfg_create_release_evidence` bundle with 4 compliance gates (artifact coverage, DRC, ERC, HV safety), stable content hash, machine-readable verdict (#208)
* **compat:** KiCad 11 headless-IPC strategy — `kicad-ipc-headless` backend, `headless_ipc_available` property, `KICAD_11_HEADLESS_IPC_MIN_VERSION` constant (#192)
* **ir:** semantic EDA intermediate representation — data model, KiCad → IR parser, lint, diff, and `sch_get_circuit_ir` MCP tool (#199)
* **library:** enrich component intelligence with lifecycle, RoHS, datasheet URL, and filters (#200)
* **routing:** close FreeRouting loop with headless SES apply and `generate_board_constraints` tool (#204, #202)
* **visual:** closed-loop visual verification and diff with alpha-channel fix (#207)
* **evals:** golden project corpus and eval harness (#210)
* **mcp:** protocol contract tests, progress/cancellation tests, and output-schema evolution policy (#209)
* **agent:** project design workflow phase state machine surface (#194, #195)

### Bug Fixes

* fix visual diff alpha-channel bug — flatten RGBA onto white before pixel diff
* fix 3 integration test failures (router orphans, toolsets drift, snapshot drift)
* add SWIG guard CI test to block `import pcbnew` in source

## [3.14.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.14.0...mcp-server-v3.14.1) (2026-06-21)


### Bug Fixes

* harden ChatGPT app server ([#182](https://github.com/oaslananka/kicad-mcp-pro/issues/182)) ([c5f6368](https://github.com/oaslananka/kicad-mcp-pro/commit/c5f6368bfa33fa8034d28fa3cf36c208d8c37fd1))
* support pin labels on power symbols ([#185](https://github.com/oaslananka/kicad-mcp-pro/issues/185)) ([291bf62](https://github.com/oaslananka/kicad-mcp-pro/commit/291bf62f40cfb6b1849db954a1193442267e7de5))

## [3.14.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.13.0...mcp-server-v3.14.0) (2026-06-21)


### Features

* add tool-selection eval harness and golden dataset ([#174](https://github.com/oaslananka/kicad-mcp-pro/issues/174)) ([ca93d94](https://github.com/oaslananka/kicad-mcp-pro/commit/ca93d94ce3c4af5bc80f821115ef4dac545e3301))


### Bug Fixes

* address code-review feedback on merged [#167](https://github.com/oaslananka/kicad-mcp-pro/issues/167) ([#172](https://github.com/oaslananka/kicad-mcp-pro/issues/172)) ([3bf7bb3](https://github.com/oaslananka/kicad-mcp-pro/commit/3bf7bb3d8e9a498a2f8292d737926a946056f50e))


### Documentation

* fix CLI command examples ([e76c79e](https://github.com/oaslananka/kicad-mcp-pro/commit/e76c79eba0f12a7830ae3ac471b9946472934e7d))

## [3.13.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.12.1...mcp-server-v3.13.0) (2026-06-21)


### Features

* add project release readiness workflow ([5fa6f1c](https://github.com/oaslananka/kicad-mcp-pro/commit/5fa6f1cbfd18cc76b3945e2a3506d947934758e3))
* **erc:** expose structured run_erc finding metadata ([a744635](https://github.com/oaslananka/kicad-mcp-pro/commit/a744635d5ec5a61890aa7691179c19047197e01c))
* harden tool contracts and operating mode coverage ([5e67cfc](https://github.com/oaslananka/kicad-mcp-pro/commit/5e67cfcaf4d49052149f1cdb99dbd994302f3de1))


### Bug Fixes

* avoid generic regulator contract false matches ([0b91796](https://github.com/oaslananka/kicad-mcp-pro/commit/0b91796101fdbe8366176a93ff333f0be8271fee))
* clear vertical pin terminals from symbol text ([7b3bec0](https://github.com/oaslananka/kicad-mcp-pro/commit/7b3bec06b89700dfb30a6985e0b9b7a556331be4))
* handle partial document availability in kicad_get_version ([41e031a](https://github.com/oaslananka/kicad-mcp-pro/commit/41e031a37428c259fc7d7981a2a32fe2ee5eb934))
* ignore explicit no-connect pins in connectivity gate ([cbaefaf](https://github.com/oaslananka/kicad-mcp-pro/commit/cbaefafef8ee97f29566c14b5a8f4a5196713889))
* ignore informational gate metrics in findings ([3f3f197](https://github.com/oaslananka/kicad-mcp-pro/commit/3f3f19779d17f0ec475867cd042b61e6617eb366))
* keep dense pin label terminals on natural rows ([3c2f400](https://github.com/oaslananka/kicad-mcp-pro/commit/3c2f400feecac7f24f50c521c7e66355d163e020))
* preserve schematic paper size on build ([8cbecf6](https://github.com/oaslananka/kicad-mcp-pro/commit/8cbecf680dc598e52003419e3e14c7013615a5d2))
* preserve unsnapped power symbol coordinates ([b10794d](https://github.com/oaslananka/kicad-mcp-pro/commit/b10794ddfb7ca68b5153b45f975126f5c89f7623))
* resolve ci lint failure in schematic render error path ([88d3a52](https://github.com/oaslananka/kicad-mcp-pro/commit/88d3a52d7d6d061c2f2c92cc2c4d1389cf5015f5))
* satisfy typecheck in capability parity and schematic tools ([4c1d8b4](https://github.com/oaslananka/kicad-mcp-pro/commit/4c1d8b4802ace1d0c1fdd5f964ef61b3e3c399c3))
* use power symbols for pin label power terminals ([c2fb17b](https://github.com/oaslananka/kicad-mcp-pro/commit/c2fb17b738cbe8bffb2ca8f4127b1516cbdaee22))
* warn on checkout version drift in doctor ([59a54f8](https://github.com/oaslananka/kicad-mcp-pro/commit/59a54f8de43f3593eff60ce3b12da28aa91955ea))

## [3.12.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.12.0...mcp-server-v3.12.1) (2026-06-18)


### Bug Fixes

* load CLI on Typer versions without the vendored _click module ([#105](https://github.com/oaslananka/kicad-mcp-pro/issues/105)) ([5dc2b9f](https://github.com/oaslananka/kicad-mcp-pro/commit/5dc2b9f9669b98875a6a448c40ef6d96fae023b3))
* silence mypy no-redef on the typer/click fallback import ([#106](https://github.com/oaslananka/kicad-mcp-pro/issues/106)) ([6e51411](https://github.com/oaslananka/kicad-mcp-pro/commit/6e514112c1484a865836fdf7c0a49afc422dc1dd))
* sync tauri.conf.json version to 3.12.0 ([#102](https://github.com/oaslananka/kicad-mcp-pro/issues/102)) ([90add7a](https://github.com/oaslananka/kicad-mcp-pro/commit/90add7a47e30fa83ac6a984332573a657d5511e1))


### Documentation

* add centered hero tagline and quick links to README ([#104](https://github.com/oaslananka/kicad-mcp-pro/issues/104)) ([9b680b5](https://github.com/oaslananka/kicad-mcp-pro/commit/9b680b53ae037797ffa5f8434048fa2577d08cdd))
* center README badges and show total downloads ([#103](https://github.com/oaslananka/kicad-mcp-pro/issues/103)) ([b7eeb7e](https://github.com/oaslananka/kicad-mcp-pro/commit/b7eeb7e5b4833c8a200012385560dd89b9ac8990))
* tidy README badges and add PyPI/npm download badges ([#100](https://github.com/oaslananka/kicad-mcp-pro/issues/100)) ([29ab016](https://github.com/oaslananka/kicad-mcp-pro/commit/29ab0164b8fcab2ab1dd669073e905df10c29768))

## [3.12.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.11.0...mcp-server-v3.12.0) (2026-06-18)


### Features

* **dashboard:** surface AI agent setup and prompt links in the sidebar ([#99](https://github.com/oaslananka/kicad-mcp-pro/issues/99)) ([db56aa8](https://github.com/oaslananka/kicad-mcp-pro/commit/db56aa83a7230beab0ae72ef832d9ea4be2cd356))


### Bug Fixes

* **gui:** pin a working backend version and stop the startup timeout from failing on cold installs ([#97](https://github.com/oaslananka/kicad-mcp-pro/issues/97)) ([8d15056](https://github.com/oaslananka/kicad-mcp-pro/commit/8d15056d032484cd9683f2d9b244758cb907075d))
* sync GUI app version in tauri.conf.json and auto-bump it on release ([#98](https://github.com/oaslananka/kicad-mcp-pro/issues/98)) ([5c0b6b5](https://github.com/oaslananka/kicad-mcp-pro/commit/5c0b6b563bc3c97fd77676dec1f6c9984e6a1ff8))


### Documentation

* add MCP client guides for Cline, Windsurf, Continue, and Zed ([#96](https://github.com/oaslananka/kicad-mcp-pro/issues/96)) ([102f662](https://github.com/oaslananka/kicad-mcp-pro/commit/102f662f1d43393a0be0524c96d16c48482676ba))
* unpin version from README install/transport examples ([#94](https://github.com/oaslananka/kicad-mcp-pro/issues/94)) ([d4d6955](https://github.com/oaslananka/kicad-mcp-pro/commit/d4d6955f8968a3c7c785c929dd91d2d4f8e38bb8))

## [3.11.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.10.0...mcp-server-v3.11.0) (2026-06-17)


### Features

* apply routed Specctra SES to the board headlessly (P4-T1) ([#91](https://github.com/oaslananka/kicad-mcp-pro/issues/91)) ([0563efc](https://github.com/oaslananka/kicad-mcp-pro/commit/0563efce3d5f54aa413cddde9f325d010f974a78))
* selective re-validation after edit completes first-class edit mode (P4-T4) ([#88](https://github.com/oaslananka/kicad-mcp-pro/issues/88)) ([d827523](https://github.com/oaslananka/kicad-mcp-pro/commit/d82752362b9924b54868a778a457f1ceed803a4e))


### Bug Fixes

* correct Specctra SES coordinate scale (1 mm = 1000 units, not 10000) ([#92](https://github.com/oaslananka/kicad-mcp-pro/issues/92)) ([565a020](https://github.com/oaslananka/kicad-mcp-pro/commit/565a02030d68cdb2b0bcddd325f5f5a1014ef66f))
* discover symbol/footprint libraries via sym-/fp-lib-table ([#78](https://github.com/oaslananka/kicad-mcp-pro/issues/78)) ([#90](https://github.com/oaslananka/kicad-mcp-pro/issues/90)) ([72fce79](https://github.com/oaslananka/kicad-mcp-pro/commit/72fce791eaf87e48255807799a19595923c34d8a))

## [3.10.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.9.2...mcp-server-v3.10.0) (2026-06-17)


### Features

* 2-D finite-difference copper-plane thermal spreading solver (P3-T4) ([1aa70c5](https://github.com/oaslananka/kicad-mcp-pro/commit/1aa70c5bee163b82f74f52f58648e30e69f9ae6f))
* add KiCad capability-parity matrix and kicad_capability_parity tool (P0-T4) ([c742a9e](https://github.com/oaslananka/kicad-mcp-pro/commit/c742a9e0a303dc1245163490a384b959522f8947))
* bound deferred tool registration with a timeout (P5-T5) ([081f87b](https://github.com/oaslananka/kicad-mcp-pro/commit/081f87b05e949b75a18fae638a0c4e3cc70e481e))
* complete error transient-class and tool idempotency contract (P1-T5, K9) ([97460dd](https://github.com/oaslananka/kicad-mcp-pro/commit/97460dd587316e78a04a7142075bad1c939331bd))
* component derating + approved-vendor (AVL) sourcing gate (P4-T3) ([2e5e3e9](https://github.com/oaslananka/kicad-mcp-pro/commit/2e5e3e954a6a2004abf83f69f16b8b5cd9a30ae5))
* deterministic convergence-based placement, no wall-clock cap (P4-T2, K7) ([cade887](https://github.com/oaslananka/kicad-mcp-pro/commit/cade8877d6158f214c394cf39b5ebcf028a60148))
* deterministic, provenance-stamped reproducible release manifest (P2-T5) ([a6d9de2](https://github.com/oaslananka/kicad-mcp-pro/commit/a6d9de21790a7f272af5d0103fc31550830e89c8))
* edit-impact analysis to scope re-validation after edits (P4-T4) ([fca853f](https://github.com/oaslananka/kicad-mcp-pro/commit/fca853ffcdcfc016af00fbd10170423110c08722))
* field-solver adapter seam + honest impedance method labeling (P3-T1) ([11a4a4d](https://github.com/oaslananka/kicad-mcp-pro/commit/11a4a4d10ebff4a4b3bed83e4f71cc44ce197b1a))
* high-speed channel insertion-loss / eye analysis via ngspice (P3-T3) ([e3f3778](https://github.com/oaslananka/kicad-mcp-pro/commit/e3f377833a73267c253773c8d800438c7864cf2e))
* honest FreeRouting manual-step handling and headless DSN attempt (P1-T7, K1) ([e0154f5](https://github.com/oaslananka/kicad-mcp-pro/commit/e0154f572b51ab23973d631187dff3a493433420))
* IPC-2221 current-density fusing + honest distributed-PDN labeling (P3-T2) ([4e278d8](https://github.com/oaslananka/kicad-mcp-pro/commit/4e278d8f8bad3decb02de826ee92df983f905783))
* IPC-7351B footprint validation hard-gate for chip packages (P4-T3) ([6db8e46](https://github.com/oaslananka/kicad-mcp-pro/commit/6db8e461b9555acc425c30364c954ded64872a35))
* live Mouser keyword-search client completes the distributor trio (P4-T3) ([ee613ae](https://github.com/oaslananka/kicad-mcp-pro/commit/ee613ae712923d280667892fb882bfc99fbf178b))
* manufacturing sign-off report binding requirements to checks (P5-T3) ([de3c500](https://github.com/oaslananka/kicad-mcp-pro/commit/de3c500fdecbd4b451876af93608485e5cfec1c9))
* Nexar lifecycle/RoHS sourcing data + actionable quota error (P4-T3) ([f6b98c7](https://github.com/oaslananka/kicad-mcp-pro/commit/f6b98c7ddc9941c3bb5ea259d005efec67db7adc))
* parity coverage-regression gate, baseline, and README badge (P5-T6) ([b02eebe](https://github.com/oaslananka/kicad-mcp-pro/commit/b02eebe0400c7457de1d49a633114dd934cd21bf))
* PDN + thermal solver-adapter seams with honest method labeling (P3-T2/T4 seams) ([8d3af87](https://github.com/oaslananka/kicad-mcp-pro/commit/8d3af879ee02197c6d87f952d7caf7b449502a9c))
* rate-limit the bridge daemon against floods and pairing brute force (P5-T5, K8) ([1fecc9d](https://github.com/oaslananka/kicad-mcp-pro/commit/1fecc9d5ebb009db87091daf6828cba82fca3624))
* real DigiKey Product Information (v4) client (P4-T3) ([b9b36d4](https://github.com/oaslananka/kicad-mcp-pro/commit/b9b36d43880ddacd2691ab3c655b1ee401c9c8ae))
* real Nexar Supply client + .env credential loading (P4-T3) ([d797759](https://github.com/oaslananka/kicad-mcp-pro/commit/d797759413c1de9a43c5fc2e306a9ca2d4edac4b))
* real PASS/WARN/FAIL verdicts for SI gates (P1-T3, K2) ([915c752](https://github.com/oaslananka/kicad-mcp-pro/commit/915c752dd900c2388750f6c53924829d826d0ada))
* real task cancellation + execution timeout in the Tasks layer (P5-T5) ([c1f96cb](https://github.com/oaslananka/kicad-mcp-pro/commit/c1f96cbcabeb879007b37dd5e186a54f76064e13))
* round-trip-safe schematic edit primitive with corruption guard (P2-T1/T2, K5/K6) ([2e1dbf6](https://github.com/oaslananka/kicad-mcp-pro/commit/2e1dbf66f44e2e687743ea5075d43e531eeffd70))
* structural IPC error classification + restart cache invalidation (P5-T5) ([bdb7cb4](https://github.com/oaslananka/kicad-mcp-pro/commit/bdb7cb4d87727f879b9367c3520c3e8b6e70943f))
* structured verdict payloads for high-traffic gate tools (P1-T4) ([ee3c21a](https://github.com/oaslananka/kicad-mcp-pro/commit/ee3c21a6b2b27f6954a7530b26635330169351ac))


### Bug Fixes

* align main ruleset with real CI check names + guard (P5-T4) ([f23ac33](https://github.com/oaslananka/kicad-mcp-pro/commit/f23ac3328f6b58a5013d59d1ad097f74ca48aac2))
* bump compatibility.yaml version from 3.9.1 to 3.9.2 ([a9ef4ff](https://github.com/oaslananka/kicad-mcp-pro/commit/a9ef4ff2d85b0862b69f77812910a81450d88426))
* bump hardcoded version refs from 3.9.1 to 3.9.2 in tests, dashboard, compatibility, README ([40a080b](https://github.com/oaslananka/kicad-mcp-pro/commit/40a080b1b3251d0fce46e621be5a4808731fc18e))
* bump playwright e2e test version assertion v3.9.1 -&gt; v3.9.2 ([28ffa0a](https://github.com/oaslananka/kicad-mcp-pro/commit/28ffa0a49453848cc1d68945fe1941f2fe540a05))
* **chatgpt-app:** add path-traversal guards, XSS escaping, and rate limiting ([0084de5](https://github.com/oaslananka/kicad-mcp-pro/commit/0084de587e8639a50caebde230e2ac35c165bcaa))
* **ci:** repair container build hash-pinning and patch starlette CVE-2026-54283 ([023ee30](https://github.com/oaslananka/kicad-mcp-pro/commit/023ee30dc25dc4c015f8f981a3baa4a0b89f5c3d))
* resolve 15 pre-existing schematic integration test failures ([f298b5a](https://github.com/oaslananka/kicad-mcp-pro/commit/f298b5a2580f12f19f16442c2bd7fc3818d5d133))
* surface partially-unresolved nets in sch_build_circuit result (P2-T4) ([b046f86](https://github.com/oaslananka/kicad-mcp-pro/commit/b046f866ac55f16fe682920b1e84e9df38755f75))


### Documentation

* add root ARCHITECTURE.md and link from README (P0-T1) ([0b231f6](https://github.com/oaslananka/kicad-mcp-pro/commit/0b231f60bc13db4ae8afa851ba85662c6e795724))
* add synced error-code catalog and consolidate install docs (P1-T8) ([d2497a8](https://github.com/oaslananka/kicad-mcp-pro/commit/d2497a87bbe15ae4aff25bd5d4c9025dda667a2e))
* bus-factor governance — succession, continuity, tool on-ramp (P5-T1) ([a2e243c](https://github.com/oaslananka/kicad-mcp-pro/commit/a2e243cce78ce59bd94d43eeb05a3b73b43fbada))
* doc-code honesty pass for footprints, sourcing, and analysis (P1-T6, K10/K4) ([4e1a5e9](https://github.com/oaslananka/kicad-mcp-pro/commit/4e1a5e9a4057f1864f6f1425f3cc6cde799e570a))
* document SERVER_INITIALIZING in the error catalog (fix sync test) ([847e7e6](https://github.com/oaslananka/kicad-mcp-pro/commit/847e7e6b819b85702e6c4e5d67c895fad31d5314))
* regenerate tool catalog (311-&gt;314) for schematic label tools ([b887175](https://github.com/oaslananka/kicad-mcp-pro/commit/b88717569a32c63f5db665e345e708ab183bdaa1))
* regenerate tool catalog for P1-T7 routing summary changes ([6e5d910](https://github.com/oaslananka/kicad-mcp-pro/commit/6e5d910c329e028f9730c1a793dad478982d9ff2))
* **security:** rigorous threat model with verified CLI-injection/path controls (P5-T2, K8) ([b075b44](https://github.com/oaslananka/kicad-mcp-pro/commit/b075b446ef2eb8d561aaee3e3f1b4fd07ade1e13))
* turn manufacturing-export skeleton into a real sourcing-to-signoff guide ([daba9e3](https://github.com/oaslananka/kicad-mcp-pro/commit/daba9e3372e601a0c5d19de3b6f1e6c43840b24c))

## [Unreleased]

### Added

### Fixed

### Changed

## [3.9.1](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.9.0...mcp-server-v3.9.1) (2026-06-10)


### Fixed

- Resolved CI test failure (`test_readme_listing_references_use_current_package_version`) caused by README version marker not matching the table format in `check_submission_readiness.py`.
- Pinned `ruff!=0.15.10` in dev dependencies to avoid a dyld rebase crash on macOS ARM64 runners.
- Fixed TypeScript syntax error in `apps-sdk/src/server.ts` where optional chaining was incorrectly applied after a type assertion.
- Removed the final obsolete release-token setup instruction.
- Hardened release workflows against excessive permissions, template injection,
  and publish-job cache poisoning.
- Restored the missing root contribution guide and required README sections.
- Restored the Tauri Rust format and Clippy quality gates.

### Changed

- Aligned the enforced full-suite coverage baseline with the measured repository
  coverage so the local quality gate detects regressions and remains runnable.

## [3.9.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.8.0...mcp-server-v3.9.0) (2026-06-07)


### Features

* add SPICE model assignment and library management tools ([ec14eb6](https://github.com/oaslananka/kicad-mcp-pro/commit/ec14eb6c4dc01d0632b1f4b6b8ac3fd5cbe1c9f0))
* **cli:** add init, status, log commands with improved errors ([e66a6ef](https://github.com/oaslananka/kicad-mcp-pro/commit/e66a6ef20e461651dc2983915a8f5054b89c9e74))
* complete all 20-phase plan — 22 new tools, 31 new files, full KiCad MCP feature parity ([34a1d92](https://github.com/oaslananka/kicad-mcp-pro/commit/34a1d92001cae2ca7d8936a0b01a2a3386022276))
* **dev:** add hot reload, inspector command, IPC mock fixtures, better error logging, pre-commit pytest ([ed583f0](https://github.com/oaslananka/kicad-mcp-pro/commit/ed583f04c1b98d76000e630b07e1a3f79c87d505))


### Bug Fixes

* address issues [#56](https://github.com/oaslananka/kicad-mcp-pro/issues/56), [#57](https://github.com/oaslananka/kicad-mcp-pro/issues/57), [#61](https://github.com/oaslananka/kicad-mcp-pro/issues/61) (pagination, DNP test, canary extension) ([1d4e7b3](https://github.com/oaslananka/kicad-mcp-pro/commit/1d4e7b39fe059b8dc2b89d4a1f0acf22cdeedeeb))
* **ci:** update sync_mcp_metadata.py source with correct descriptions and empty remotes ([9889890](https://github.com/oaslananka/kicad-mcp-pro/commit/98898905e95a0a0a4c626d3d390348c5247ba94c))
* guard watch and _run_with_watch params against leaked OptionInfo objects ([bef4a06](https://github.com/oaslananka/kicad-mcp-pro/commit/bef4a064dd7a6ef58d3d2acbca9a9d82f529a53d))
* KiCad IPC lifecycle — TTL cache, exponential backoff, IpcDisconnectedError ([cd930c7](https://github.com/oaslananka/kicad-mcp-pro/commit/cd930c7997e1ea727330b4ac12fdea427e0b9b58)), closes [#42](https://github.com/oaslananka/kicad-mcp-pro/issues/42)
* move importlib.util import to top of tray.py to fix ruff E402 ([8f3c230](https://github.com/oaslananka/kicad-mcp-pro/commit/8f3c23012c55c768cbbcc591caaafe625c1af230))
* remove structuredContent from error CallToolResult to avoid IPC schema validation error ([12a4982](https://github.com/oaslananka/kicad-mcp-pro/commit/12a4982a60aae9dfbc7f0ee25aeeab9d89e5fdfc))
* resolve all 15 audit issues from TEMP audit ([48dec8c](https://github.com/oaslananka/kicad-mcp-pro/commit/48dec8c61e2452f71eb53cf07459fca16307166b))
* resolve mypy type errors in tray.py and routes.py ([70dd6bf](https://github.com/oaslananka/kicad-mcp-pro/commit/70dd6bf1dc0ef411aa53da34a240004498465b2b))
* ruff format for 4 files (net_analysis.py, test_project_embedded_files.py, test_validation_tools.py, test_variants_extended.py) ([4095167](https://github.com/oaslananka/kicad-mcp-pro/commit/409516783d1f2648c66a1c85be8f3706c567252a))
* **server.json:** correct default port from 8090 to 3334 ([cbaab66](https://github.com/oaslananka/kicad-mcp-pro/commit/cbaab666c9f8aa11ec079b85127af522df9951ce))
* sync MCP metadata generator with server.json to fix CI metadata check ([1cf031d](https://github.com/oaslananka/kicad-mcp-pro/commit/1cf031dbd214f97fc2b860b1ad2897a62d71df9a))
* **tests:** update kicad 9.x removal assertion to 3.9.0 after compatibility.yaml change ([2a048cf](https://github.com/oaslananka/kicad-mcp-pro/commit/2a048cfc9ded6dcec15d8393eae0f1295553fdc9))
* three CI test failures (cli missing binary, footprint 3d dir, Dockerfile UV_VERSION) ([c2512da](https://github.com/oaslananka/kicad-mcp-pro/commit/c2512daded1d369e11aac7805ca44f1123a79f47))
* **typecheck:** resolve 7 mypy strict errors in server.py ([dacca41](https://github.com/oaslananka/kicad-mcp-pro/commit/dacca4133880ac4d2ab95cb81a1d2e248b504350))
* **watch:** start server in subprocess, kill and respawn on changes ([26473f2](https://github.com/oaslananka/kicad-mcp-pro/commit/26473f21fc2213590108d438c3afd3911437ddca))


### Documentation

* sync tools-reference after pcb_export_stats profile update ([683ad46](https://github.com/oaslananka/kicad-mcp-pro/commit/683ad46bd1e3cf07fa56f92b63b5dcc3d92357bb))

## [3.8.0](https://github.com/oaslananka/kicad-mcp-pro/releases/tag/mcp-server-v3.8.0) (2026-06-06)

### Added

- **Phase 2 CLI-parity tools** — 20+ new footprint, symbol, jobset, upgrade, and
  manufacturing board import wrappers completing KiCad 10.0.3 CLI parity.
- **3D render formats**: BREP, GLB, GenCAD, IPC-D356, PLY, STL, U3D, VRML, PS
  with camera panning controls and variant support.
- **Schematic export expansion**: DXF, SVG, PS, python_bom, sch_upgrade.
- **Footprint tools**: `fp_export_svg`, `fp_upgrade`.
- **Symbol tools**: `sym_export_svg`, `sym_upgrade`.
- **Jobset tools**: `jobset_run`, `jobset_list_templates`, `jobset_list_outputs`.
- **Manufacturing board import**: PADS, gEDA, Specctra, Allegro (blocked) formats.
- **KiCad 10.0.3 contract canaries**: shared fixtures, Windows primary smoke
  coverage, scheduled 9.x/10.x lanes.
- **Doctor diagnostics**: `kicad-mcp-pro doctor`, JSON diagnostics, and redacted
  support bundles for setup troubleshooting.

### Fixed

- **Security**: Path traversal hardening across footprint, symbol, jobset, and
  upgrade tools — output paths validated with `resolve_under` and `Path().name`.
- **Fragile import in manufacturing.py**: `_run_cli_variants` imported from
  `.export_support` instead of `.export`.
- **Integer division bug**: `_human_size` uses float division preserving
  fractional byte sizes across KB/MB/GB conversions.
- **Pan logic**: Simplified falsy check for `pan_x`/`pan_y` in 3D render tool.
- **CI pipeline**: Format, lint, and typecheck errors resolved across all
  platforms (macOS, Windows, Linux).

### Deprecated

- Marked KiCad 9.x as a deprecated best-effort compatibility line in MCP
  discovery metadata while retaining scheduled non-blocking canary coverage.

## [3.7.6](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.7.5...mcp-server-v3.7.6) (2026-06-05)

### Bug Fixes

- **ci:** harden scorecard workflow ([#27](https://github.com/oaslananka/kicad-mcp-pro/issues/27)) ([f5a163d](https://github.com/oaslananka/kicad-mcp-pro/commit/f5a163dfc297839c6752a83669af4d0ee55af18b))
- **security:** add gitleaks pre-commit hook ([#28](https://github.com/oaslananka/kicad-mcp-pro/issues/28)) ([5dad852](https://github.com/oaslananka/kicad-mcp-pro/commit/5dad85216ef50fc6feb8e4feac2fc39e84f0f29e))

## [3.7.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.6.0...mcp-server-v3.7.0) (2026-06-03)

### Features

- initial migration from kicad-studio-kit monorepo ([#1](https://github.com/oaslananka/kicad-mcp-pro/issues/1)) ([be9b16f](https://github.com/oaslananka/kicad-mcp-pro/commit/be9b16f33aaea94fbea525edd173a93a7e3e5012))
- publish protocol-schemas as public npm package ([f09a57e](https://github.com/oaslananka/kicad-mcp-pro/commit/f09a57ebedeab9a28c5bab6f34052baf1a4aed49))

### Bug Fixes

- add repository.url for npm provenance verification ([42045f5](https://github.com/oaslananka/kicad-mcp-pro/commit/42045f5d35404c22c3023806c1714e768ba4f1f0))
- handle scoped tarball name mismatch in verify-npm-release, make publish idempotent ([#5](https://github.com/oaslananka/kicad-mcp-pro/issues/5)) ([6e8f09b](https://github.com/oaslananka/kicad-mcp-pro/commit/6e8f09b92fdae9ab0cd6f2a97ad2df26ccc2c731))
- pass NPM_TOKEN as NODE_AUTH_TOKEN for publish ([48a27fa](https://github.com/oaslananka/kicad-mcp-pro/commit/48a27fa4e5f26bf276076962446c150ccb22f4ec))
- **protocol-schemas:** export package.json for require.resolve consumers ([e4c6f6f](https://github.com/oaslananka/kicad-mcp-pro/commit/e4c6f6f75c70ea63eec5fd55063fcdc913e7ac94))
- restore release readiness baseline ([bc08eca](https://github.com/oaslananka/kicad-mcp-pro/commit/bc08eca753a32da76355ad1c1fb20a8ddcceb6b2)), closes [#6](https://github.com/oaslananka/kicad-mcp-pro/issues/6)

## [3.6.0](https://github.com/oaslananka/kicad-mcp-pro/compare/mcp-server-v3.5.2...mcp-server-v3.6.0) (2026-05-27)

### Features

- **compat:** add release compatibility matrix ([f35ba2d](https://github.com/oaslananka/kicad-mcp-pro/commit/f35ba2d34327a51890ad702cba7b188f10597a4b))
- **kicad-mcp-pro:** add multi-arch container publishing ([db4f98a](https://github.com/oaslananka/kicad-mcp-pro/commit/db4f98a3cccd3dbd2e504d44662f743b0b3cf9b6))
- **kicad-mcp-pro:** add multi-arch container publishing ([2dc0ebc](https://github.com/oaslananka/kicad-mcp-pro/commit/2dc0ebcfa2d755278a833149d81c44ec2dc26d5f))
- **kicad-mcp-pro:** add OpenTelemetry observability ([b34ab19](https://github.com/oaslananka/kicad-mcp-pro/commit/b34ab192f59c6186a6090951139c8b801612641d))
- **kicad-mcp-pro:** add OpenTelemetry observability ([b4f38b8](https://github.com/oaslananka/kicad-mcp-pro/commit/b4f38b80b4c4ceeecd2acf73e92354ae1aee8f9a))
- **kicad-mcp-pro:** add structured logging lifecycle ([3e4f9bf](https://github.com/oaslananka/kicad-mcp-pro/commit/3e4f9bf03b25d58328de9ea5baf645ee35f7cde9))
- **kicad-mcp-pro:** add structured logging lifecycle ([8293e25](https://github.com/oaslananka/kicad-mcp-pro/commit/8293e25840f2ee8dbbeb56466e58353e01c15bc3))
- **kicad-studio/kicad-mcp-pro:** add doctor diagnostics ([88dca0c](https://github.com/oaslananka/kicad-mcp-pro/commit/88dca0cc015a24d50b8d8b2db948783be68240ff)), closes [#74](https://github.com/oaslananka/kicad-mcp-pro/issues/74)
- **kicad-studio/kicad-mcp-pro:** add KiCad IPC capability gating ([835e488](https://github.com/oaslananka/kicad-mcp-pro/commit/835e48820404ad93c24b8cfd66bb68710ef2983c))
- **kicad-studio/kicad-mcp-pro:** add KiCad IPC capability gating ([c81db7a](https://github.com/oaslananka/kicad-mcp-pro/commit/c81db7ac31b275be1d667d12eb61cdb96ad03cd7))
- **kicad-studio/kicad-mcp-pro:** add localization infrastructure ([49f949e](https://github.com/oaslananka/kicad-mcp-pro/commit/49f949e7dc4914a8a4fc58486eca388694da1a60))
- **kicad-studio/kicad-mcp-pro:** add localization infrastructure ([fbe63e0](https://github.com/oaslananka/kicad-mcp-pro/commit/fbe63e0d156e6d044cc5b515e1919b51ea86581e))
- **kicad-studio/kicad-mcp-pro:** add monorepo dev doctor ([7766750](https://github.com/oaslananka/kicad-mcp-pro/commit/77667509d6ffef1e9c5779b63701b95c39433939))
- **kicad-studio/kicad-mcp-pro:** add monorepo dev doctor ([11f2168](https://github.com/oaslananka/kicad-mcp-pro/commit/11f2168c9482daeceff89f74806b21697d4fc9df))
- **kicad-studio/kicad-mcp-pro:** add operating modes ([2cd849a](https://github.com/oaslananka/kicad-mcp-pro/commit/2cd849a050e0119cd9ec7bb02463b3e37ff0a35a)), closes [#73](https://github.com/oaslananka/kicad-mcp-pro/issues/73)
- **kicad-studio/kicad-mcp-pro:** add opt-in privacy-safe reporting ([55ca498](https://github.com/oaslananka/kicad-mcp-pro/commit/55ca498d881d30cb725e532b6200bccefe3662e0))
- **kicad-studio/kicad-mcp-pro:** add opt-in privacy-safe reporting ([4d0e902](https://github.com/oaslananka/kicad-mcp-pro/commit/4d0e902d938fa196a9d9c4c4468c918f7205b2b7))
- **kicad-studio/kicad-mcp-pro:** add product release provenance evidence ([#195](https://github.com/oaslananka/kicad-mcp-pro/issues/195)) ([e2caccd](https://github.com/oaslananka/kicad-mcp-pro/commit/e2caccd5663e394585b017554305ef0954b62d66))
- **kicad-studio/kicad-mcp-pro:** add shared protocol schemas package ([684ef9f](https://github.com/oaslananka/kicad-mcp-pro/commit/684ef9fd9b8363914120a7228fa8cbf82e65d4db)), closes [#53](https://github.com/oaslananka/kicad-mcp-pro/issues/53)
- **kicad-studio/kicad-mcp-pro:** add STEPZ and XAO exports ([b098507](https://github.com/oaslananka/kicad-mcp-pro/commit/b098507762c456a875a4525108ab7eea58a60172)), closes [#232](https://github.com/oaslananka/kicad-mcp-pro/issues/232)
- **mcp:** add server info capabilities contract ([759ef3a](https://github.com/oaslananka/kicad-mcp-pro/commit/759ef3ae7c18d6c0f87eb1049ccc80d743eb3bc9))
- **repo:** add KiCad 10 parity matrix ([394f819](https://github.com/oaslananka/kicad-mcp-pro/commit/394f81976e249ba7f728cfd11c812629d035bba5))
- **repo:** add KiCad 10.0.3 parity matrix ([7c3e9f7](https://github.com/oaslananka/kicad-mcp-pro/commit/7c3e9f7bf0d8f3bfcc9de3905f63b3a86d2c3665))
- **repo:** harden KiCad 11 IPC readiness ([41f6376](https://github.com/oaslananka/kicad-mcp-pro/commit/41f637646e51f0c557a60e10c700a38e9e077e4f)), closes [#182](https://github.com/oaslananka/kicad-mcp-pro/issues/182)

### Bug Fixes

- keep MCP manifest tests release-safe ([7688545](https://github.com/oaslananka/kicad-mcp-pro/commit/7688545af24745ea5a0ee0462fba5c2bbeea78c9))
- keep release preparation checks stable ([66123b7](https://github.com/oaslananka/kicad-mcp-pro/commit/66123b7f1b10e6c4cdf81291aaecfa7a6fb0682a))
- **kicad-mcp-pro:** bind container http to all interfaces ([b89a967](https://github.com/oaslananka/kicad-mcp-pro/commit/b89a96728cecff0a2d17190ce755c12e8044ee3a))
- **kicad-mcp-pro:** bump starlette security floor ([68cadc9](https://github.com/oaslananka/kicad-mcp-pro/commit/68cadc9203f6dca94ea4711376b11cc0e1607e48))
- **kicad-mcp-pro:** make npm launcher build smoke cross-platform ([f96baca](https://github.com/oaslananka/kicad-mcp-pro/commit/f96baca8b349856ae61bd5ee21cfed33c670bcef)), closes [#191](https://github.com/oaslananka/kicad-mcp-pro/issues/191)
- **kicad-mcp-pro:** use shared GUI smoke fixture ([18b64df](https://github.com/oaslananka/kicad-mcp-pro/commit/18b64dfc3ded282b6d9013d4dd32f56452339566)), closes [#186](https://github.com/oaslananka/kicad-mcp-pro/issues/186)
- **kicad-mcp-pro:** use trivy-clean container base ([498c212](https://github.com/oaslananka/kicad-mcp-pro/commit/498c21225c0b60ae8c8828fecb9b816ccec88168))
- **kicad-studio/kicad-mcp-pro:** mark KiCad 9.x deprecated ([11fb19a](https://github.com/oaslananka/kicad-mcp-pro/commit/11fb19a6aceb7932fd200077bc97082c725f61fb))
- **kicad-studio/kicad-mcp-pro:** mark KiCad 9.x deprecated ([11fb19a](https://github.com/oaslananka/kicad-mcp-pro/commit/11fb19a6aceb7932fd200077bc97082c725f61fb))
- **kicad-studio/kicad-mcp-pro:** mark KiCad 9.x deprecated ([c421156](https://github.com/oaslananka/kicad-mcp-pro/commit/c42115697dab897d2bbc9ae5fb20853ebf62cf04))
- **kicad-studio/kicad-mcp-pro:** raise public compatibility floors ([98283a7](https://github.com/oaslananka/kicad-mcp-pro/commit/98283a7374fcd666c392044e95aafb0c330d896e)), closes [#209](https://github.com/oaslananka/kicad-mcp-pro/issues/209)
- **kicad-studio/kicad-mcp-pro:** reset extension marketplace identity ([2f907a1](https://github.com/oaslananka/kicad-mcp-pro/commit/2f907a14c9b28b8d9c80f6581409f24ed53e66d0))
- **kicad-studio/kicad-mcp-pro:** reset extension marketplace identity ([11f3fd0](https://github.com/oaslananka/kicad-mcp-pro/commit/11f3fd0e99bdaf761e99dc733a9a8b8c26fc403f))
- link release package versions ([a5879a8](https://github.com/oaslananka/kicad-mcp-pro/commit/a5879a805594de843c9f2159747260f619183a6b))
- **mcp:** extend pcb file-backed read fallback ([0d14589](https://github.com/oaslananka/kicad-mcp-pro/commit/0d14589fb250683da95a11f1d854b3dea9e7cef9))
- **mcp:** support stateless http and pcb file fallback ([6ebe260](https://github.com/oaslananka/kicad-mcp-pro/commit/6ebe260cb005b6c3bb3dd769b96201ddafdf1047))
- **repo:** enforce pnpm supply-chain policy ([92eb31c](https://github.com/oaslananka/kicad-mcp-pro/commit/92eb31cc8ea24e296a366945a4ccff98fd421c7b))
- **repo:** enforce pnpm supply-chain policy ([92eb31c](https://github.com/oaslananka/kicad-mcp-pro/commit/92eb31cc8ea24e296a366945a4ccff98fd421c7b))
- **repo:** enforce pnpm supply-chain policy ([0943f9e](https://github.com/oaslananka/kicad-mcp-pro/commit/0943f9ed5e770bef6fb865399c360c7f01b85de4)), closes [#202](https://github.com/oaslananka/kicad-mcp-pro/issues/202)
- **security:** make python audit gate deterministic ([5350ec8](https://github.com/oaslananka/kicad-mcp-pro/commit/5350ec818e1b8d9c1a17aeec744a612a50c73044))

### Documentation

- **kicad-mcp-pro:** normalize MCP client onboarding config ([dce5001](https://github.com/oaslananka/kicad-mcp-pro/commit/dce5001e810e57a61f118a6e2885066825ecb500))
- **kicad-studio/kicad-mcp-pro/repo:** normalize changelog format ([a921810](https://github.com/oaslananka/kicad-mcp-pro/commit/a9218103228f02f26455873e83acac8e9a85d8cb))
- **kicad-studio/kicad-mcp-pro/repo:** normalize changelog format ([234e274](https://github.com/oaslananka/kicad-mcp-pro/commit/234e27446dd52141c47c776234b4275d48e2c309))
- **kicad-studio/kicad-mcp-pro/repo:** use past-tense changelog entries ([d162686](https://github.com/oaslananka/kicad-mcp-pro/commit/d162686f3a8e69a783a2ac23c71e43efd2b6bdcb))
- **kicad-studio/kicad-mcp-pro:** add agent MCP onboarding pack ([1375574](https://github.com/oaslananka/kicad-mcp-pro/commit/13755744b741b6a95369806656955417856cab0a))
- **kicad-studio:** add marketplace listing assets ([4dceac5](https://github.com/oaslananka/kicad-mcp-pro/commit/4dceac5e3a5d18cdb44bf8c406394f7944a1e5d1))
- **repo:** add platform client setup examples ([#166](https://github.com/oaslananka/kicad-mcp-pro/issues/166)) ([20440e0](https://github.com/oaslananka/kicad-mcp-pro/commit/20440e0d2d452e06225703109158390731a87346))
- **repo:** align ownership policy checks ([fa52a74](https://github.com/oaslananka/kicad-mcp-pro/commit/fa52a746c9bc19a5ab307f3327acab6a054a5a31)), closes [#64](https://github.com/oaslananka/kicad-mcp-pro/issues/64)
- **repo:** clarify MCP client config destinations ([6049ca3](https://github.com/oaslananka/kicad-mcp-pro/commit/6049ca3077db5b8e6490205a55b4581b367a0009))

## [1.0.0] - 2026-05-20

### Added

- Released the baseline KiCad MCP Pro server from the canonical monorepo.
