# Changelog

## [1.8.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.7.0...v1.8.0) (2026-12-26)


### Features

* 23 hard tasks that a cheap model mostly fails ([#238](https://github.com/FarukValjevac/Harness-Lab/issues/238)) ([5be7265](https://github.com/FarukValjevac/Harness-Lab/commit/5be726543fd914ae5846da7a7c741f7b00199ebe))
* end a round that repeats the same proposal ([#254](https://github.com/FarukValjevac/Harness-Lab/issues/254)) ([b163455](https://github.com/FarukValjevac/Harness-Lab/commit/b163455b11e531acc019878384da7453f9c2b66c))
* let the improver end a round with a reason ([#253](https://github.com/FarukValjevac/Harness-Lab/issues/253)) ([d4228dd](https://github.com/FarukValjevac/Harness-Lab/commit/d4228dd8cf5158fe7c71173e6468b3a9eeea3791))
* show rounds with nothing to propose in the history ([#255](https://github.com/FarukValjevac/Harness-Lab/issues/255)) ([72240a8](https://github.com/FarukValjevac/Harness-Lab/commit/72240a8484ab9ee5e17a107963b716b5f6221964))
* v002, the outcome of the first round of improvement ([#241](https://github.com/FarukValjevac/Harness-Lab/issues/241)) ([a26f2c3](https://github.com/FarukValjevac/Harness-Lab/commit/a26f2c3a69263ee1457a76e60b769fedcb046cea))


### Bug Fixes

* refuse a workspace below another job's folder ([#245](https://github.com/FarukValjevac/Harness-Lab/issues/245)) ([237fdef](https://github.com/FarukValjevac/Harness-Lab/commit/237fdefeae964f7c791bfd888ed33618bd4d4941))
* rounds on the code can pass their checks, with the first records ([#244](https://github.com/FarukValjevac/Harness-Lab/issues/244)) ([1f3bda4](https://github.com/FarukValjevac/Harness-Lab/commit/1f3bda4a623926bc84d1f576c41a4052b70336c9))


### Documentation

* a study over models, with what each part adds ([#242](https://github.com/FarukValjevac/Harness-Lab/issues/242)) ([b04aaf0](https://github.com/FarukValjevac/Harness-Lab/commit/b04aaf0dfcff6a85ec96fa2d115c4af5ba14ce41))
* show the 3B model's 0 of 4 to 4 of 4 the same way everywhere ([#247](https://github.com/FarukValjevac/Harness-Lab/issues/247)) ([2179c4e](https://github.com/FarukValjevac/Harness-Lab/commit/2179c4eac209b682ab3b6cd4eb2133de9a1f660b))
* show the self-improvement result at the top of the README ([#246](https://github.com/FarukValjevac/Harness-Lab/issues/246)) ([9998e38](https://github.com/FarukValjevac/Harness-Lab/commit/9998e384cb37148d05ab6914b992299a41529ea6))
* the first eval on the hard tasks ([#239](https://github.com/FarukValjevac/Harness-Lab/issues/239)) ([56e27ab](https://github.com/FarukValjevac/Harness-Lab/commit/56e27abf12fdcb4ee68be6f8726f94146d3d9c84))
* the README for v2 ([#243](https://github.com/FarukValjevac/Harness-Lab/issues/243)) ([b7424e1](https://github.com/FarukValjevac/Harness-Lab/commit/b7424e1069e6429b0eccddf34872d1b40f34256b))

## [1.7.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.6.0...v1.7.0) (2026-12-25)


### Features

* a judge grades research answers against a reference ([#227](https://github.com/FarukValjevac/Harness-Lab/issues/227)) ([1483d6d](https://github.com/FarukValjevac/Harness-Lab/commit/1483d6d9284522dc8fa498c1eef8a93df3d06982))
* a second model can screen what the agent reads ([#218](https://github.com/FarukValjevac/Harness-Lab/issues/218)) ([7868408](https://github.com/FarukValjevac/Harness-Lab/commit/7868408e01220faf62748ce894bdca03f313f20c))
* add rounds of improvement that wait for approval ([#232](https://github.com/FarukValjevac/Harness-Lab/issues/232)) ([c806dfb](https://github.com/FarukValjevac/Harness-Lab/commit/c806dfbbb37027966f3069bb4e3d3dc03e48b3e1))
* add the improver and its tools ([#231](https://github.com/FarukValjevac/Harness-Lab/issues/231)) ([6be2cba](https://github.com/FarukValjevac/Harness-Lab/commit/6be2cba438f7e8e5bb3719d34ec4325778ac745e))
* admit only hard tasks that a bare model mostly fails ([#226](https://github.com/FarukValjevac/Harness-Lab/issues/226)) ([8d6b4f5](https://github.com/FarukValjevac/Harness-Lab/commit/8d6b4f5bfb42c1a11a4a0dd0fbc66807eff34978))
* cap the dollars per feature, and every harness part as middleware ([#206](https://github.com/FarukValjevac/Harness-Lab/issues/206)) ([1cdfad1](https://github.com/FarukValjevac/Harness-Lab/commit/1cdfad132b85902cbac4a61ea25abff5555b288d))
* choose the harness parts as a list ([#207](https://github.com/FarukValjevac/Harness-Lab/issues/207)) ([076254e](https://github.com/FarukValjevac/Harness-Lab/commit/076254e97922a76cbeb9b78d9d5fc9ebc084107c))
* decide in code whether a new version is kept ([#230](https://github.com/FarukValjevac/Harness-Lab/issues/230)) ([f36c2f1](https://github.com/FarukValjevac/Harness-Lab/commit/f36c2f17c360f7b7c054a1c05fbb6b45572e559d))
* harness ping checks every configured role ([#204](https://github.com/FarukValjevac/Harness-Lab/issues/204)) ([7eb2aef](https://github.com/FarukValjevac/Harness-Lab/commit/7eb2aef714dba1ff1c5c2f45b74b621214c4e5ef))
* keep a round within its spending limit ([#233](https://github.com/FarukValjevac/Harness-Lab/issues/233)) ([bfd8de7](https://github.com/FarukValjevac/Harness-Lab/commit/bfd8de728e22864d9c668b142b6ea9a015c92c19))
* keep harness versions as files and name them in results ([#223](https://github.com/FarukValjevac/Harness-Lab/issues/223)) ([d115130](https://github.com/FarukValjevac/Harness-Lab/commit/d115130ffbfbcd6da36631a6ef5d21ffc8838e42))
* let a model write candidate hard tasks ([#221](https://github.com/FarukValjevac/Harness-Lab/issues/221)) ([25f1091](https://github.com/FarukValjevac/Harness-Lab/commit/25f1091f9ce5b9a927442bb35012f5bc5034107b))
* let a round change the harness's own code ([#235](https://github.com/FarukValjevac/Harness-Lab/issues/235)) ([3df4bc7](https://github.com/FarukValjevac/Harness-Lab/commit/3df4bc7ef0d7f0c79a2094d2ee31c02da60ddf91))
* record tokens and dollars for every model call ([#203](https://github.com/FarukValjevac/Harness-Lab/issues/203)) ([6b8f669](https://github.com/FarukValjevac/Harness-Lab/commit/6b8f6696d713b979d2d5331a1ae9f77ed070efde))
* refuse proposals that touch the fence ([#229](https://github.com/FarukValjevac/Harness-Lab/issues/229)) ([5d67409](https://github.com/FarukValjevac/Harness-Lab/commit/5d67409aeb8c1becb0a782214c3d332a80b45836))
* resume a stopped job from its last finished step ([#219](https://github.com/FarukValjevac/Harness-Lab/issues/219)) ([459f79e](https://github.com/FarukValjevac/Harness-Lab/commit/459f79e52f637a481f496ca495f38d8af95c0494))
* run a job as a graph, with a second attempt per feature ([#209](https://github.com/FarukValjevac/Harness-Lab/issues/209)) ([adfc671](https://github.com/FarukValjevac/Harness-Lab/commit/adfc6716811357a869952d213e5e5984d3f648da))
* run Claude models with their own settings and prices ([#212](https://github.com/FarukValjevac/Harness-Lab/issues/212)) ([a907dbc](https://github.com/FarukValjevac/Harness-Lab/commit/a907dbcde9ecd2dc53b45191250e49705ebfc830))
* run eval tasks on several workers at once ([#220](https://github.com/FarukValjevac/Harness-Lab/issues/220)) ([739f966](https://github.com/FarukValjevac/Harness-Lab/commit/739f96682c923f7de4a8ef539cb739955a031545))
* run one split of the hard tasks ([#224](https://github.com/FarukValjevac/Harness-Lab/issues/224)) ([1cd73d6](https://github.com/FarukValjevac/Harness-Lab/commit/1cd73d6a34f038a2fb79520171ce4563aec02bda))
* run the agent on LangChain's create_agent ([#200](https://github.com/FarukValjevac/Harness-Lab/issues/200)) ([330b3dc](https://github.com/FarukValjevac/Harness-Lab/commit/330b3dc114ca4f9568981460f860cef54c475d53))
* send finished traces to Langfuse when its keys are set ([#228](https://github.com/FarukValjevac/Harness-Lab/issues/228)) ([6dafdb1](https://github.com/FarukValjevac/Harness-Lab/commit/6dafdb1e0e22f1f00fc0be2cdd70fde848defaf0))
* show cost, time, finished share and noise in eval results ([#225](https://github.com/FarukValjevac/Harness-Lab/issues/225)) ([7d9faee](https://github.com/FarukValjevac/Harness-Lab/commit/7d9faee2534d48277962118105c80b8fb9524148))
* show the history of rounds ([#234](https://github.com/FarukValjevac/Harness-Lab/issues/234)) ([c7eff00](https://github.com/FarukValjevac/Harness-Lab/commit/c7eff00b8a11d07923233a0c40fae7a1ec4c4ba8))
* study what each part adds under several worker models ([#236](https://github.com/FarukValjevac/Harness-Lab/issues/236)) ([39eaa77](https://github.com/FarukValjevac/Harness-Lab/commit/39eaa775d912bb4645aa583f27fce2cc98f78f88))
* the hard practice project, Lumen Collective ([#208](https://github.com/FarukValjevac/Harness-Lab/issues/208)) ([c7fdbeb](https://github.com/FarukValjevac/Harness-Lab/commit/c7fdbeb21c81022ee9c2270df4db4ee65d01769f))


### Bug Fixes

* files from the sandbox belong to the user on Linux ([#217](https://github.com/FarukValjevac/Harness-Lab/issues/217)) ([f654e57](https://github.com/FarukValjevac/Harness-Lab/commit/f654e5721078ac90bb6fb1ea67c12af4a925f819))


### Documentation

* describe v2 for contributors and coding agents ([#237](https://github.com/FarukValjevac/Harness-Lab/issues/237)) ([89dd6dd](https://github.com/FarukValjevac/Harness-Lab/commit/89dd6dd16d3d6489ba507509a1fed4d7f7a44585))
* keep the results overview to the published runs ([#215](https://github.com/FarukValjevac/Harness-Lab/issues/215)) ([5066b9a](https://github.com/FarukValjevac/Harness-Lab/commit/5066b9a9246e82f443d75c98150ff5e321b8f06b))
* mark the README's results as work in progress ([#213](https://github.com/FarukValjevac/Harness-Lab/issues/213)) ([97acf83](https://github.com/FarukValjevac/Harness-Lab/commit/97acf8306d8e07872946a85aa5ba382f566f8ad2))
* results of the ablations with v2's agent loop ([#222](https://github.com/FarukValjevac/Harness-Lab/issues/222)) ([adb2df3](https://github.com/FarukValjevac/Harness-Lab/commit/adb2df3b6c28fab44c2b0e4cc5c872e7158d359d))
* results of v2's agent loop on all 12 tasks ([#210](https://github.com/FarukValjevac/Harness-Lab/issues/210)) ([3841828](https://github.com/FarukValjevac/Harness-Lab/commit/3841828d8706f7adc1d4825350016f6f612fbefd))
* say that later runs don't confirm the first result yet ([#216](https://github.com/FarukValjevac/Harness-Lab/issues/216)) ([a44770d](https://github.com/FarukValjevac/Harness-Lab/commit/a44770d872566e8658430d85dd8c5d98d6f6b0bc))

## [1.6.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.5.1...v1.6.0) (2026-12-24)


### Features

* record when the reviewer lets work through ([#196](https://github.com/FarukValjevac/Harness-Lab/issues/196)) ([96f3303](https://github.com/FarukValjevac/Harness-Lab/commit/96f33031ae5eaeea9715a15ac9b4b6110b11c8f4))


### Bug Fixes

* keep git metadata and job state read-only in the sandbox ([#190](https://github.com/FarukValjevac/Harness-Lab/issues/190)) ([d48994c](https://github.com/FarukValjevac/Harness-Lab/commit/d48994ca7852b136295682075a3bc5f472d308da))
* keep the harness's own file access inside the workspace ([#192](https://github.com/FarukValjevac/Harness-Lab/issues/192)) ([ae3af03](https://github.com/FarukValjevac/Harness-Lab/commit/ae3af037ecc41c27f42854b003484a06e16d1edf))
* refuse to start a job over uncommitted work or an unfinished job ([#193](https://github.com/FarukValjevac/Harness-Lab/issues/193)) ([1061eb9](https://github.com/FarukValjevac/Harness-Lab/commit/1061eb98dfd1ced63b0f9d7bee480364e2cf95e2))
* tell every configuration the research answer format ([#197](https://github.com/FarukValjevac/Harness-Lab/issues/197)) ([978d7d0](https://github.com/FarukValjevac/Harness-Lab/commit/978d7d0618f3672e8d62e5c0fe04234cbd9e7746))


### Documentation

* add a Quickstart for Linux ([#199](https://github.com/FarukValjevac/Harness-Lab/issues/199)) ([3014c39](https://github.com/FarukValjevac/Harness-Lab/commit/3014c39da884c5eabfcac9ea6032aedcc15d75fd))
* describe v2 and the models as the code has them ([#195](https://github.com/FarukValjevac/Harness-Lab/issues/195)) ([e1895df](https://github.com/FarukValjevac/Harness-Lab/commit/e1895dfd31e83488b0c8743e8ff76e78c60d5405)), closes [#182](https://github.com/FarukValjevac/Harness-Lab/issues/182)

## [1.5.1](https://github.com/FarukValjevac/Harness-Lab/compare/v1.5.0...v1.5.1) (2026-12-24)


### Documentation

* let the maintainer's agents merge reviewed pull requests ([#186](https://github.com/FarukValjevac/Harness-Lab/issues/186)) ([4ea0b3d](https://github.com/FarukValjevac/Harness-Lab/commit/4ea0b3df6f2b4673cb8b0ccb65d598eabb0e226a))

## [1.5.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.4.0...v1.5.0) (2026-12-20)


### Features

* add harness.parts and a drop-in LangChain example ([#177](https://github.com/FarukValjevac/Harness-Lab/issues/177)) ([d87269c](https://github.com/FarukValjevac/Harness-Lab/commit/d87269ca67d94a5c473e35e807e9371589d2369e))

## [1.4.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.3.0...v1.4.0) (2026-12-14)


### Features

* a chat model for each role, for four providers ([#176](https://github.com/FarukValjevac/Harness-Lab/issues/176)) ([e3cc464](https://github.com/FarukValjevac/Harness-Lab/commit/e3cc46490eee965bae1e93c8e8125f5e1071286e))


### Documentation

* name the v1.3.0 release as v1 instead of a v1.0 tag ([#174](https://github.com/FarukValjevac/Harness-Lab/issues/174)) ([6d30982](https://github.com/FarukValjevac/Harness-Lab/commit/6d30982a1866348586e33fc8049f3265cccb8308))

## [1.3.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.2.0...v1.3.0) (2026-12-13)


### Features

* add trace event filters ([#171](https://github.com/FarukValjevac/Harness-Lab/issues/171)) ([263ea69](https://github.com/FarukValjevac/Harness-Lab/commit/263ea692d1c749b00e89c3bd68b9eb51e57f8699))

## [1.2.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.1.1...v1.2.0) (2026-12-13)


### Features

* name eval results by what they compare and never overwrite one ([#169](https://github.com/FarukValjevac/Harness-Lab/issues/169)) ([1176bb6](https://github.com/FarukValjevac/Harness-Lab/commit/1176bb69c0f23f86382839945335dab636a45b52)), closes [#168](https://github.com/FarukValjevac/Harness-Lab/issues/168)


### Documentation

* four TOML files in v2 instead of six ([#167](https://github.com/FarukValjevac/Harness-Lab/issues/167)) ([561a32a](https://github.com/FarukValjevac/Harness-Lab/commit/561a32aa0e949a8a4b359e4aafc23ef83e08aa30)), closes [#166](https://github.com/FarukValjevac/Harness-Lab/issues/166)

## [1.1.1](https://github.com/FarukValjevac/Harness-Lab/compare/v1.1.0...v1.1.1) (2026-12-13)


### Documentation

* lead the README with the result, describe v2 and tidy the layout ([#163](https://github.com/FarukValjevac/Harness-Lab/issues/163)) ([26076e5](https://github.com/FarukValjevac/Harness-Lab/commit/26076e59362e1704d511fa52db5e21730b01dcde)), closes [#162](https://github.com/FarukValjevac/Harness-Lab/issues/162) [#164](https://github.com/FarukValjevac/Harness-Lab/issues/164)

## [1.1.0](https://github.com/FarukValjevac/Harness-Lab/compare/v1.0.0...v1.1.0) (2026-12-13)


### Features

* print a one-line summary from harness trace ([#160](https://github.com/FarukValjevac/Harness-Lab/issues/160)) ([b54c734](https://github.com/FarukValjevac/Harness-Lab/commit/b54c7346bac3e3ddee34217eef730f2b9c9d8255))


### Bug Fixes

* let release-please pass on runs without a release pull request ([#159](https://github.com/FarukValjevac/Harness-Lab/issues/159)) ([9673944](https://github.com/FarukValjevac/Harness-Lab/commit/96739444170c38a7d78e46b2ddc3f1207828303d)), closes [#158](https://github.com/FarukValjevac/Harness-Lab/issues/158)

## [1.0.0](https://github.com/FarukValjevac/Harness-Lab/compare/v0.1.0...v1.0.0) (2026-12-13)


### Features

* agent loop with limits ([#29](https://github.com/FarukValjevac/Harness-Lab/issues/29)) ([aa0b297](https://github.com/FarukValjevac/Harness-Lab/commit/aa0b297e24b617facfdc2bf6d1f2b7c8207e314a))
* checks the agent cannot ignore ([#33](https://github.com/FarukValjevac/Harness-Lab/issues/33)) ([d1510b0](https://github.com/FarukValjevac/Harness-Lab/commit/d1510b0afaf28390045e21c618494e9ef2608585))
* citation checks for research answers ([#38](https://github.com/FarukValjevac/Harness-Lab/issues/38)) ([98b8933](https://github.com/FarukValjevac/Harness-Lab/commit/98b8933df330205d087acb435b9910c23b4e5245))
* context reset with a handoff note ([#36](https://github.com/FarukValjevac/Harness-Lab/issues/36)) ([8f8f168](https://github.com/FarukValjevac/Harness-Lab/commit/8f8f168a786d4390603d93ecf30933e89fb411b0))
* eval runner and results table ([#41](https://github.com/FarukValjevac/Harness-Lab/issues/41)) ([96cf847](https://github.com/FarukValjevac/Harness-Lab/commit/96cf847cae24d0836cd252df69a1e8a624eaf6f4))
* feature list, progress file and commits ([#35](https://github.com/FarukValjevac/Harness-Lab/issues/35)) ([01e736c](https://github.com/FarukValjevac/Harness-Lab/commit/01e736cdd5a1885b97a4258d34ac9c2a2c7a781f))
* guides with AGENTS.md map and task specs ([#32](https://github.com/FarukValjevac/Harness-Lab/issues/32)) ([c917b80](https://github.com/FarukValjevac/Harness-Lab/commit/c917b80325911faaab5634d314f7417fb322d94a))
* handle free-tier rate limits and pause on daily caps ([#61](https://github.com/FarukValjevac/Harness-Lab/issues/61)) ([74dc1e3](https://github.com/FarukValjevac/Harness-Lab/commit/74dc1e334a0fbc797af2c9eec07734a0eaec2883))
* harness ping checks that the model can call tools ([#60](https://github.com/FarukValjevac/Harness-Lab/issues/60)) ([b1e4647](https://github.com/FarukValjevac/Harness-Lab/commit/b1e46476ab4e056ace28bcee84af4b3da075c040))
* learn from failures ([#42](https://github.com/FarukValjevac/Harness-Lab/issues/42)) ([dc14d25](https://github.com/FarukValjevac/Harness-Lab/commit/dc14d25683f71d6afc5bb0079c2ab2a083b421be))
* practice project and task suite ([#40](https://github.com/FarukValjevac/Harness-Lab/issues/40)) ([4220762](https://github.com/FarukValjevac/Harness-Lab/commit/42207628e0c90e0e57343ab26cf3865b480fae1b))
* presets for free hosted model APIs ([#59](https://github.com/FarukValjevac/Harness-Lab/issues/59)) ([6d22675](https://github.com/FarukValjevac/Harness-Lab/commit/6d22675b89704bb7f2f21918bff9b255adf54542))
* record provider, model and tokens in traces and results ([#62](https://github.com/FarukValjevac/Harness-Lab/issues/62)) ([f8cd0bc](https://github.com/FarukValjevac/Harness-Lab/commit/f8cd0bc7ea916b04c69eaffce9ff29edb50e5042))
* reviewer agent with a rubric ([#34](https://github.com/FarukValjevac/Harness-Lab/issues/34)) ([218826b](https://github.com/FarukValjevac/Harness-Lab/commit/218826b9c92fde5a4937bd3d8dfc422ed29fa60c))
* sandboxed command tool ([#31](https://github.com/FarukValjevac/Harness-Lab/issues/31)) ([f34a281](https://github.com/FarukValjevac/Harness-Lab/commit/f34a281d78a78156e08b901ba49984bdba13846b))
* talk to any OpenAI-compatible model ([#28](https://github.com/FarukValjevac/Harness-Lab/issues/28)) ([f5146ee](https://github.com/FarukValjevac/Harness-Lab/commit/f5146eebfb399232b60b6f8109aafda318b7de9d))
* traces and a trace viewer ([#39](https://github.com/FarukValjevac/Harness-Lab/issues/39)) ([f161e37](https://github.com/FarukValjevac/Harness-Lab/commit/f161e3766ee04cb5f23932dad2209267203967f2))
* web tools to fetch pages and search Wikipedia ([#37](https://github.com/FarukValjevac/Harness-Lab/issues/37)) ([da4d1cc](https://github.com/FarukValjevac/Harness-Lab/commit/da4d1cc62cc016ed6a869dab1c6d12848166f6e3))
* workspace file and search tools ([#30](https://github.com/FarukValjevac/Harness-Lab/issues/30)) ([444249f](https://github.com/FarukValjevac/Harness-Lab/commit/444249f774ce5453c9a05fc0173ea0e169d3ab6c))


### Bug Fixes

* follow web redirects one hop at a time ([#151](https://github.com/FarukValjevac/Harness-Lab/issues/151)) ([36741dd](https://github.com/FarukValjevac/Harness-Lab/commit/36741dd771c536d34dcf0a21db0b698eb908fc5b)), closes [#150](https://github.com/FarukValjevac/Harness-Lab/issues/150)
* start CI on the branch release-please reports ([#156](https://github.com/FarukValjevac/Harness-Lab/issues/156)) ([72f4a30](https://github.com/FarukValjevac/Harness-Lab/commit/72f4a30086e7fcbf08acf09804307e1faed847ef)), closes [#155](https://github.com/FarukValjevac/Harness-Lab/issues/155)
* what the first eval run revealed ([#44](https://github.com/FarukValjevac/Harness-Lab/issues/44)) ([3c0af5e](https://github.com/FarukValjevac/Harness-Lab/commit/3c0af5ed09410b9fd4752e029fb9534e556faa26))


### Documentation

* add code standards and process ([#153](https://github.com/FarukValjevac/Harness-Lab/issues/153)) ([307c647](https://github.com/FarukValjevac/Harness-Lab/commit/307c647bdcf7bec61d7759a5e552f87b0c10113a)), closes [#152](https://github.com/FarukValjevac/Harness-Lab/issues/152)
* add contributor documents ([#65](https://github.com/FarukValjevac/Harness-Lab/issues/65)) ([f39960d](https://github.com/FarukValjevac/Harness-Lab/commit/f39960d220656f6ae1e0c35f4bae5912fcc3f153))
* add the single-part ablation results ([#53](https://github.com/FarukValjevac/Harness-Lab/issues/53)) ([a0e625e](https://github.com/FarukValjevac/Harness-Lab/commit/a0e625e1dd2ab7d02c32fbc12ccb2fedaf98514a))
* add the v2 spec and plan ([#144](https://github.com/FarukValjevac/Harness-Lab/issues/144)) ([ed32ad8](https://github.com/FarukValjevac/Harness-Lab/commit/ed32ad82639b5ef4c688aa0c84f2a03dae6d401d)), closes [#143](https://github.com/FarukValjevac/Harness-Lab/issues/143)
* create the harness-coder model in the Quickstart ([#63](https://github.com/FarukValjevac/Harness-Lab/issues/63)) ([741942a](https://github.com/FarukValjevac/Harness-Lab/commit/741942ab27823ba188cecec6b5c8f3f587647610))
* explain why harness-lab exists ([#47](https://github.com/FarukValjevac/Harness-Lab/issues/47)) ([c0dbea1](https://github.com/FarukValjevac/Harness-Lab/commit/c0dbea12c95f86d6f81b8f0b6427c6da6e4be9bd))
* point the README to faruk-valjevac.at ([#49](https://github.com/FarukValjevac/Harness-Lab/issues/49)) ([4b25bb3](https://github.com/FarukValjevac/Harness-Lab/commit/4b25bb3077bf24df4a86bcf230f715504acdef0a))
* use the new repository name Harness-Lab ([#51](https://github.com/FarukValjevac/Harness-Lab/issues/51)) ([74f9564](https://github.com/FarukValjevac/Harness-Lab/commit/74f9564f69bc8539b842034711efaaeff3367fb4))
