"""Política de autorización: permisos por rol + condición por causa asignada.

El token de Keycloak aporta la identidad y los roles; la decisión final se toma
aquí, en el dominio (el gateway no reemplaza la autorización del servicio).
"""

from __future__ import annotations

from dataclasses import dataclass, field


class Perm:
    CASE_READ = "case:read"
    WORKFLOW_READ = "workflow:read"
    WORKFLOW_EVALUATE = "workflow:evaluate"
    WORKFLOW_REVIEW = "workflow:review"
    WORKFLOW_BATCH = "workflow:batch"
    INTEGRITY_VERIFY = "integrity:verify"
    INTEGRITY_ANCHOR = "integrity:anchor"
    INTEGRITY_SUPPRESS = "integrity:suppress"
    OPENDATA_PREPARE = "opendata:prepare"
    OPENDATA_APPROVE = "opendata:approve"
    AUDIT_READ = "audit:read"
    KNOWLEDGE_ADMIN = "knowledge:admin"
    RESEARCH_READ = "research:read"
    AUTHENTICATED = "authenticated"
    ASSIGNMENTS_MANAGE = "assignments:manage"
    SECURITY_MANAGE = "security:manage"


ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    'assignment-manager':frozenset({Perm.ASSIGNMENTS_MANAGE}),
    'security-operator':frozenset({Perm.AUDIT_READ,Perm.SECURITY_MANAGE}),
    "data-protection-officer": frozenset({Perm.INTEGRITY_SUPPRESS,Perm.INTEGRITY_VERIFY}),
    "judicial-user": frozenset(
        {Perm.CASE_READ, Perm.WORKFLOW_READ, Perm.WORKFLOW_EVALUATE, Perm.INTEGRITY_VERIFY}
    ),
    "reviewer": frozenset(
        {Perm.CASE_READ, Perm.WORKFLOW_READ, Perm.WORKFLOW_REVIEW, Perm.WORKFLOW_BATCH, Perm.INTEGRITY_VERIFY, Perm.INTEGRITY_ANCHOR}
    ),
    "researcher": frozenset(
        {
            Perm.CASE_READ,
            Perm.WORKFLOW_READ,
            Perm.WORKFLOW_EVALUATE,
            Perm.WORKFLOW_BATCH,
            Perm.INTEGRITY_VERIFY,
            Perm.OPENDATA_PREPARE,
            Perm.RESEARCH_READ,
        }
    ),
    "knowledge-approver": frozenset({Perm.WORKFLOW_READ, Perm.KNOWLEDGE_ADMIN, Perm.RESEARCH_READ}),
    "opendata-reviewer": frozenset({Perm.WORKFLOW_READ, Perm.OPENDATA_APPROVE, Perm.INTEGRITY_VERIFY}),
    "security-auditor": frozenset(
        {Perm.WORKFLOW_READ, Perm.AUDIT_READ, Perm.INTEGRITY_VERIFY, Perm.INTEGRITY_ANCHOR}
    ),
}

# Permisos que además exigen que la causa esté asignada al sujeto.
CASE_SCOPED = frozenset({Perm.CASE_READ, Perm.WORKFLOW_EVALUATE, Perm.WORKFLOW_REVIEW})


@dataclass(frozen=True)
class Principal:
    subject: str = "anonymous"
    authenticated: bool = False
    roles: tuple[str, ...] = ()
    auth_method: str = "none"           # session | bearer | none
    token_id: str = ""
    error: str = ""
    permissions: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def from_claims(cls, claims: dict, auth_method: str) -> "Principal":
        roles = tuple(sorted(r for r in (claims.get("realm_access") or {}).get("roles", []) if r in ROLE_PERMISSIONS))
        perms: set[str] = {Perm.AUTHENTICATED}
        for role in roles:
            perms |= ROLE_PERMISSIONS[role]
        return cls(
            subject=str(claims.get("preferred_username") or claims.get("sub") or "unknown"),
            authenticated=True,
            roles=roles,
            auth_method=auth_method,
            token_id=str(claims.get("jti") or claims.get("sid") or ""),
            permissions=frozenset(perms),
        )

    def has(self, permission: str) -> bool:
        return self.authenticated and permission in self.permissions

    def public_dict(self) -> dict:
        return {
            "subject": self.subject,
            "authenticated": self.authenticated,
            "roles": list(self.roles),
            "permissions": sorted(self.permissions),
            "auth_method": self.auth_method,
        }


ANONYMOUS = Principal()
