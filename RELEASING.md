# Releasing

1. **Version.** Set the same number in `bindings/python/pyproject.toml`, `bindings/node/package.json` and `core/package.blood`, and
   put what changed at the top of `CHANGELOG.md`. That file becomes the text of the GitHub release.
2. **Build.** Push a tag. The `release` workflow builds both wheels and the npm package, tries them, and makes the GitHub release:

   ```sh
   git tag v0.1.0 && git push origin v0.1.0
   gh run watch
   gh release download v0.1.0 -D build/release
   ```

3. **PyPI.** You need an account and an API token from https://pypi.org/manage/account/token/:

   ```sh
   pip install twine
   twine upload build/release/*.whl
   ```

4. **npm.** You need an account:

   ```sh
   npm login
   npm publish build/release/turboimg-0.1.0.tgz
   ```

5. **Try both** in an empty folder: `pip install turboimg` and `npm install turboimg`.

For the first release only: the README on `master` says the packages aren't out yet. Once step 5 works, put the finished one live:

```sh
git switch master && git merge origin/published && git push origin master
```

A version number can never be used twice on PyPI or npm, so check the files from step 2 before steps 3 and 4.
