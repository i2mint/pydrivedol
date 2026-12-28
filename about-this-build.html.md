# About this build

This documentation was built on **2026-12-28 06:11 UTC** from commit 82b401c on branch master, for **pydrivedol 0.0.20** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.20) is behind the latest release on PyPI (0.0.21): `pip install pydrivedol` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 82b401c97de2596a1c21d6b9e0dc1331c88ca992 |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/pydrivedol     |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/pydrivedol                                                             |
| Run          | 52237168759                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 82b401c97de2596a1c21d6b9e0dc1331c88ca992 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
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

Latest release: 0.0.21, newer than the documented version (0.0.20).

## Reproduce

```bash
git clone https://github.com/i2mint/pydrivedol && cd pydrivedol
git checkout 82b401c97de2596a1c21d6b9e0dc1331c88ca992
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
