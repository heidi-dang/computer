"""Application services shared by CPTR API surfaces.

Public exports are loaded lazily so importing a low-level service cannot
eagerly import workspace orchestration and cycle back into its caller.
"""
from importlib import import_module

_EXPORTS = {
    'WorkspaceTaskError': ('cptr.services.workspace_tasks', 'WorkspaceTaskError'),
    'WorkspaceTaskService': ('cptr.services.workspace_tasks', 'WorkspaceTaskService'),
    'AmbiguousWorkspaceError': ('cptr.services.workspace_resolver', 'AmbiguousWorkspaceError'),
    'ResolutionResult': ('cptr.services.workspace_resolver', 'ResolutionResult'),
    'ResolutionStage': ('cptr.services.workspace_resolver', 'ResolutionStage'),
    'UnsafeResolutionError': ('cptr.services.workspace_resolver', 'UnsafeResolutionError'),
    'WorkspaceNotFoundError': ('cptr.services.workspace_resolver', 'WorkspaceNotFoundError'),
    'WorkspaceResolver': ('cptr.services.workspace_resolver', 'WorkspaceResolver'),
    'WorkspaceResolverError': ('cptr.services.workspace_resolver', 'WorkspaceResolverError'),
    'resolve_workspace': ('cptr.services.workspace_resolver', 'resolve_workspace'),
    'resolve_workspace_for_user': ('cptr.services.workspace_resolver', 'resolve_workspace_for_user'),
    'BoundedWorkersEvidence': ('cptr.services.workspace_context', 'BoundedWorkersEvidence'),
    'CheckpointDivergence': ('cptr.services.workspace_context', 'CheckpointDivergence'),
    'EnvironmentEvidence': ('cptr.services.workspace_context', 'EnvironmentEvidence'),
    'FdxEvidence': ('cptr.services.workspace_context', 'FdxEvidence'),
    'InstructionContext': ('cptr.services.workspace_context', 'InstructionContext'),
    'LspEvidence': ('cptr.services.workspace_context', 'LspEvidence'),
    'MemoryEvidence': ('cptr.services.workspace_context', 'MemoryEvidence'),
    'ProjectEvidence': ('cptr.services.workspace_context', 'ProjectEvidence'),
    'RepoEvidence': ('cptr.services.workspace_context', 'RepoEvidence'),
    'WorkspaceContextCompiler': ('cptr.services.workspace_context', 'WorkspaceContextCompiler'),
    'WorkspaceContextCompilerProtocol': ('cptr.services.workspace_context', 'WorkspaceContextCompilerProtocol'),
    'WorkspaceContextService': ('cptr.services.workspace_context', 'WorkspaceContextService'),
    'WorkspaceContextSnapshot': ('cptr.services.workspace_context', 'WorkspaceContextSnapshot'),
    'WorkspaceContextSnapshotService': ('cptr.services.workspace_context', 'WorkspaceContextSnapshotService'),
    'workspace_context_service': ('cptr.services.workspace_context', 'workspace_context_service'),
}

__all__ = [
    "AmbiguousWorkspaceError",
    "BoundedWorkersEvidence",
    "CheckpointDivergence",
    "EnvironmentEvidence",
    "FdxEvidence",
    "InstructionContext",
    "LspEvidence",
    "MemoryEvidence",
    "ProjectEvidence",
    "ResolutionResult",
    "ResolutionStage",
    "RepoEvidence",
    "UnsafeResolutionError",
    "WorkspaceNotFoundError",
    "WorkspaceResolver",
    "WorkspaceResolverError",
    "WorkspaceTaskError",
    "WorkspaceTaskService",
    "WorkspaceContextCompiler",
    "WorkspaceContextCompilerProtocol",
    "WorkspaceContextService",
    "WorkspaceContextSnapshot",
    "WorkspaceContextSnapshotService",
    "resolve_workspace",
    "resolve_workspace_for_user",
    "workspace_context_service",
]


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(module), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
