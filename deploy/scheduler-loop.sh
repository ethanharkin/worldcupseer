#!/bin/sh
# Dependency-free scheduler for the deployed `scheduler` service.
#
# Replaces supercronic, which crashed at startup as PID 1 in this container
# ("Failed to fork exec" from its process reaper). This loop just runs the two
# refresh jobs every 15 minutes — slightly more often than the local Windows split
# (fixtures 30 / closing 15), but well within the API budgets (the budget guards
# cap spend, fixtures is ~1 call, and the closing job only spends Odds-API credits
# when a game is inside the look-ahead window). Output goes to the container logs.
#
# `|| true` keeps the loop alive even if a job hard-fails; the job scripts already
# log their own per-command failures.
while true; do
  echo "[$(date -u '+%Y-%m-%d %H:%M:%S')] scheduler tick"
  sh /schedules/refresh-fixtures.sh || true
  sh /schedules/capture-closing.sh || true
  sleep 900
done
