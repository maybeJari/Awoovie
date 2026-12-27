# Contributing

Thanks for wanting to help! Bug reports, ideas and code are all welcome. Please follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Bugs and ideas

Look through the [open issues](https://github.com/maybeJari/Awoovie/issues) first, then
[make a new one](https://github.com/maybeJari/Awoovie/issues/new/choose). Questions are answered faster on
[Discord](https://discord.gg/Jari).

Never report a security problem in a public issue. The [security policy](SECURITY.md) says how to do it
privately.

## Code

For anything bigger than a small fix, open an issue before you start. That way you don't spend time on
something that doesn't fit.

1. Fork the repository and make a branch.
2. Start the app with `python src/app.py`. It keeps its settings in `data`, which Git ignores.
   Something new that not everyone needs is best as a [plugin](docs/plugins.md). You can also share one from
   your own repository, without a pull request here.
3. Make your change and try it. If it changes a page, look at it on a small screen too.
   Then run `python src/plugin_check.py`. It says so when a plugin would stop working because of it.
4. Update the [guide](docs/guide.md) if something works differently now.
5. Open a pull request that says what changed, why, and how you tried it.

One pull request should do one thing. Leave `VERSION` as it is, it changes with a release.

## Style

- Python uses only the standard library and has to work on 3.9. Ask first if you want to add a package.
- Format Python with `black -l 110`, and the pages with `prettier --print-width 110 --single-quote`.
- Leave `pdf.js` and `pdf-worker.js` in `src/pages/public` alone, they come from Mozilla.
- Keep comments short, and use them to say why.
- Labels and buttons use Title Case. Full sentences don't.
- Video links have to play without signing in, because VRChat players can't do that.

## Never include

Anything from the `data` or `server` folder, passwords, keys, real server addresses, or media you don't
have the rights to.

Your code is shared under the [MIT license](LICENSE), like the rest of the project.
