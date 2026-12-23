# About this build

This documentation was built on **2026-12-23 16:07 UTC** from commit 449d8a5 on branch master, for **pydrivedol 0.0.17** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 449d8a5708bebb8ce0daad369e2dc73b302d7d04 |
| Branch              | master                                   |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/pydrivedol     |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/pydrivedol                                                             |
| Run          | 51377074258                                                                   |
| Ref          | refs/heads/master                                                             |
| Event commit | 449d8a5708bebb8ce0daad369e2dc73b302d7d04 (in the history of the built commit) |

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

Latest release: 0.0.17, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/i2mint/pydrivedol && cd pydrivedol
git checkout 449d8a5708bebb8ce0daad369e2dc73b302d7d04
pip install "epythet==0.2.28"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
