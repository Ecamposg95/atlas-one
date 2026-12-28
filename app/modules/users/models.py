"""Atlas BOS modules/users/models — Identity & Access Management.

MOONSHOT_ENGINE: Nucleus
DOMAIN: Identity & Access Management
STATUS: Stable

Phase 2 / S1 Phase B: this module owns the User, Role, PlatformRole, and
UserOrganization SQLAlchemy classes. The legacy `app/models/users.py` is
now a reverse-shim re-exporting from here.
"""
import enum

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class Role(str, enum.Enum):
    ADMINISTRADOR = "ADMINISTRADOR"
    GERENTE = "GERENTE"
    CAJERO = "CAJERO"
    DUEÑO = "DUEÑO"
    VENDEDOR = "VENDEDOR"
    SOPORTE_OPERATIVO = "SOPORTE_OPERATIVO"
    CLIENTE = "CLIENTE"
    BODEGUERO = "BODEGUERO"   # opera su bodega: sin ventas, caja ni costos (2026-12-03)


class PlatformRole(str, enum.Enum):
    SUPERADMIN = "SUPERADMIN"
    SUPPORT = "SUPPORT"
    NONE = "NONE"


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=True)

    email = Column(String, nullable=True)            # Official/system email
    personal_email = Column(String, nullable=True)

    # Extended profile
    nationality = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    dob = Column(String, nullable=True)              # "dd/mm/yyyy" string for import flexibility

    # Biometrics / FaceID
    face_encoding = Column(JSON, nullable=True)      # 128-float list from face_recognition

    password_hash = Column(String, nullable=False)

    # PIN de reimpresion PROPIO, independiente de la contrasena (mismo hash
    # bcrypt, nunca el PIN en claro). NULL = sin PIN: ese usuario solo autoriza
    # una reimpresion tecleando su contrasena, como antes de esta columna.
    # Ver app/services/reprint_auth.py. NUNCA se expone: UserRead publica el
    # derivado `has_reprint_pin`.
    reprint_pin_hash = Column(String, nullable=True)

    # create_type=False: enum type is created externally by init_db.py
    role = Column(
        Enum(Role, name="role", create_type=False),
        default=Role.CAJERO,
        nullable=False,
    )

    is_active = Column(Boolean, default=True)
    # Precio libre en caja POR PERSONA (2026-12-08): igual que
    # `branches.precio_libre_pos`, pero solo para esta usuaria. En el cobro
    # manda el precio del carrito sin el tope de descuento del 50 %. Lo
    # concede el administrador desde Usuarios; apagado por omisión.
    precio_libre_pos = Column(Boolean, default=False, nullable=False, server_default="false")
    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=True)
    # Sesiones (2026-12-15): el JWT lleva `tv`; si no coincide con esta columna
    # la sesión ya no vale. Subirla (`app.core.security.sesiones.cerrar_sesiones`)
    # cierra todas las sesiones abiertas de la persona: al cambiar su contraseña,
    # desactivarla, quitarle el rol de plataforma o a petición.
    token_version = Column(Integer, default=0, nullable=False, server_default="0")
    # Verificación en dos pasos (TOTP, app/core/security/totp.py). El secreto va
    # cifrado; `totp_activo` solo se enciende tras confirmar un código, y
    # `totp_ultimo_paso` impide reusar un código ya aceptado. Nunca se exponen.
    totp_secret = Column(String, nullable=True)
    totp_activo = Column(Boolean, default=False, nullable=False, server_default="false")
    totp_ultimo_paso = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Platform role (SaaS)
    platform_role = Column(
        Enum(PlatformRole, name="platform_role", create_type=False),
        default=PlatformRole.NONE,
        nullable=False,
    )

    # SQLAlchemy resolves "Branch" via the registry.
    branch = relationship("Branch", back_populates="users")

    @property
    def branch_name(self) -> str | None:
        return self.branch.name if self.branch else None

    @property
    def has_reprint_pin(self) -> bool:
        """Derivado para el API: si el usuario tiene PIN de reimpresion.

        El hash nunca sale de aqui; el panel de Usuarios solo necesita saber si
        hay uno configurado para mostrar "PIN configurado" y ofrecer borrarlo.
        """
        return bool(self.reprint_pin_hash)

    # Multi-tenant relation
    organizations = relationship(
        "UserOrganization",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserOrganization(Base):
    __tablename__ = "user_organizations"
    __table_args__ = {"extend_existing": True}

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    organization_id = Column(Integer, ForeignKey("organization.id"), primary_key=True)

    org_role = Column(String, default="MEMBER")     # ADMIN, MEMBER, OWNER
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="organizations")
    organization = relationship("Organization", back_populates="users_association")
