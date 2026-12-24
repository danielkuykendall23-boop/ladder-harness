#!/bin/sh
# needs: omp installed and signed in, with its model config at $MATE_WORK/.omp/agent/config.yml
# The worker of one job: omp reads its home inside the work folder and passes its exit through.
HOME="$MATE_WORK"
export HOME
exec omp "$@"
