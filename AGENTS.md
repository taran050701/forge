# Forge — System Agents & Ownership

This document describes the autonomous agents in the Forge CI system,
their responsibilities, invariants, and failure behaviors.

## Orchestrator
- Owns job scheduling and lifecycle management
- Persists job/run/attempt state
- Assigns leases to workers
- Enforces scheduling invariants

## Worker
- Executes containerized build jobs
- Streams logs and artifacts
- Heartbeats to maintain leases
- Reports completion status

## Sweeper
- Reconciles expired leases
- Requeues runs when retry budget remains
- Enforces TTL for logs and artifacts

## CLI
- Developer interface for submitting and managing jobs
- Safe to retry operations

## External Systems
- GitHub: webhook triggers and status checks
- Object storage: logs and artifacts
