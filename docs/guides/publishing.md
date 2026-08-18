---
sidebar_position: 8
---
# Publishing the repository

The repository is prepared as a public GitHub project but this source package does not create a remote repository automatically.

## First push

```bash
git init
git add .
git commit -m "feat: open-source Agent Core SDK v0.4"
git branch -M main
git remote add origin <your-github-repository>
git push -u origin main
```

## GitHub Pages

In the repository settings, configure Pages to use **GitHub Actions**. The included `Docs Pages` workflow builds `/website` and deploys `website/build`.

The workflow derives the GitHub Pages URL/base path from the repository owner and repository name, so no organization name is hardcoded in the source.

## PyPI

The release workflow uses OIDC Trusted Publishing instead of storing a long-lived PyPI token in GitHub secrets.

Configure the PyPI project/pending publisher with:

- the GitHub owner and repository;
- workflow filename `.github/workflows/release.yml`;
- environment `release`.

Then publish a release by tagging:

```bash
git tag v0.4.0
git push origin v0.4.0
```

The workflow builds the Python package, publishes it to PyPI, and creates a GitHub Release with the generated distributions attached.
