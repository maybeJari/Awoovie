# What is in here

`worker.js` is a part of Awoovie. The other scripts are not changed and come from
[Mediabunny](https://github.com/Vanilagy/mediabunny) 1.66.8, the source is there too:

| File | From | License |
| --- | --- | --- |
| `mediabunny.js` | `mediabunny`, `mediabunny.min.cjs` | [MPL 2.0](LICENSE-MPL-2.0.txt) |
| `ac3.js` | `@mediabunny/ac3`, `mediabunny-ac3.min.js` | MPL 2.0, with FFmpeg |
| `dts.js` | `@mediabunny/dts`, `mediabunny-dts.min.js` | MPL 2.0, with FFmpeg |
| `truehd.js` | `@mediabunny/truehd`, `mediabunny-truehd.min.js` | MPL 2.0, with FFmpeg |

The decoders have parts of [FFmpeg](https://ffmpeg.org) in them, under the [LGPL 2.1](LICENSE-LGPL-2.1.txt) or later.
Their folders in the source of Mediabunny say how to build them.
