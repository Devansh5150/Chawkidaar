# Agent Manager Architecture

## Overview

The Agent Manager controls agent selection, execution sandboxing, timeout enforcement, and tool dispatching for AI agents (Antigravity, Claude, custom CLI tools).

## Interfaces

- `AgentAdapter`: Interface for initializing agent sessions, streaming prompts, and retrieving code modifications.
- `AgentManager`: Factory for instantiating and configuring agent adapters based on `ProjectConfig`.

## Built

`chawkidaar/agents/adapters.py` has `ClaudeAgent`, `AntigravityAgent`, `CustomAgent` and
`MockAgent`. `create_agent` picks one from the config. Each run is one call with a time
limit, in the run's own git worktree (`chawkidaar/loops/workspace.py`).
