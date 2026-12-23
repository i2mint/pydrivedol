# About this build

This documentation was built on **2026-12-23 16:12 UTC** from commit 062d58c on branch master, for **pydrivedol 0.0.18** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.18) is behind the latest release on PyPI (0.0.19): `pip install pydrivedol` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 062d58cfd5b5049daeebdc51488d939458eed7eb |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/pydrivedol     |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/pydrivedol                                                             |
| Run          | 51378121881                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 062d58cfd5b5049daeebdc51488d939458eed7eb (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.28  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme sphinxawesome_theme) |
| accent        | #91380e                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.19, newer than the documented version (0.0.18).

## Reproduce

```bash
git clone https://github.com/i2mint/pydrivedol && cd pydrivedol
git checkout 062d58cfd5b5049daeebdc51488d939458eed7eb
pip install "epythet==0.2.28"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
