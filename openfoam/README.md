# Native models and solver sources

The source in this directory is distributed under GPL-3.0-or-later.
Keep [COPYING](COPYING) and the notices with any redistributed source.

- `boundedFireFoam/` adapts OpenCFD OpenFOAM v2206 fireFoam. Workbench
  contributors added temperature guarding and consistent sensible enthalpy
  updates. See the [change description](boundedFireFoam/README.md).
- `RTIModel/` is a Workbench extension for the OpenFOAM reacting cloud.
  See the [model and build instructions](RTIModel/README.md).

The upstream OpenFOAM project is credited to the OpenFOAM Foundation and
OpenCFD Ltd. Review the [upstream release](https://www.openfoam.com/news/main-news/openfoam-v2206)
and matching runtime before building. This source snapshot contains no compiled
solver or separately installed OpenFOAM distribution. These research components
are optional and do not enable historical FM executions in the web interface.
