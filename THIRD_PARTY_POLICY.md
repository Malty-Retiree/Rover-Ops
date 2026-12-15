# Third-party component policy

## RTAB-Map

Rover Ops does not distribute, embed, download, sign, or install RTAB-Map or
RTABMap.app. The macOS saved-map review feature can optionally use a compatible,
separately installed RTABMap.app that the operator selects. Without it, Rover
Ops remains usable for connection, guarded operation, map saving, downloading,
and already-prepared local reviews; only new 3D-review preparation is
unavailable.

RTAB-Map is not part of the Rover Ops macOS or future iOS product bundle. The
iOS/iPadOS Companion must not depend on an RTAB-Map application or include its
executables, frameworks, or resources.

The currently referenced upstream project publishes its licensing information
in its source repository. Distribution and release work must verify the exact
upstream version, build options, dependencies, and notices before any Rover Ops
feature is linked against or redistributed with third-party mapping software.
This repository currently invokes a user-selected external application rather
than redistributing it.

## Release gate

Before release, verify that the application bundle and package manifests contain
no RTAB-Map executable, framework, resource, installer, or downloaded archive.
The automated policy check in `RoverOps/test_distribution_policy.py` protects
the current macOS build script; release packaging still needs a final artifact
inspection.
