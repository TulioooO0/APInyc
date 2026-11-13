"""
Módulo de Almacenamiento en Memoria de Aclaraciones para APInyc (Fase 1)

Responsabilidades:
1. Almacenar temporalmente el estado conversacional de aclaraciones pendientes.
2. Garantizar operaciones thread-safe mediante threading.Lock.
3. Proteger contra solicitudes simultáneas concurrentes (is_processing).
4. Proveer la operación atómica record_failed_attempt() que incrementa intentos y
   libera el cerrojo de procesamiento en una única sección crítica.
5. Mantener un TTL de 5 minutos (300 segundos).
6. Preservar la sesión en caso de error técnico en la ejecución de la consulta.

Limitaciones de este almacenamiento:
- Reinicios del proceso: Los estados se guardan en la memoria RAM del servidor;
  si el servidor se reinicia, las aclaraciones pendientes se pierden limpiamente.
- Múltiples procesos: Diseñado para un proceso servidor único (workers=1). En despliegues
  con múltiples procesos/réplicas sin afinidad de sesión, se requeriría un backend
  distribuido (como Redis o PostgreSQL unlogged table).
"""

import time
import uuid
import threading
from dataclasses import dataclass
from typing import Optional, Dict, Tuple


@dataclass
class ClarificationState:
    id: str
    original_question: str
    clarification_type: str = "buffer_distance"
    created_at: float = 0.0
    expires_at: float = 0.0
    attempts: int = 0
    is_processing: bool = False


class ClarificationStore:
    """
    Almacén en memoria thread-safe para aclaraciones conversacionales pendientes.
    """

    TTL_SECONDS: int = 300       # 5 minutos
    MAX_ATTEMPTS: int = 3        # Límite máximo de intentos inválidos

    def __init__(self, ttl_seconds: int = TTL_SECONDS, max_attempts: int = MAX_ATTEMPTS):
        self.ttl_seconds = ttl_seconds
        self.max_attempts = max_attempts
        self._lock = threading.Lock()
        self._store: Dict[str, ClarificationState] = {}

    def _cleanup_expired_locked(self, now: float) -> int:
        """Purga entradas expiradas bajo el Lock ya adquirido."""
        expired_keys = [
            cid for cid, state in self._store.items()
            if now > state.expires_at
        ]
        for cid in expired_keys:
            del self._store[cid]
        return len(expired_keys)

    def save(self, original_question: str, clarification_type: str = "buffer_distance") -> str:
        """
        Crea y almacena una nueva aclaración pendiente con TTL de 5 minutos.
        Retorna el ID único generado (UUIDv4).
        """
        now = time.time()
        clarification_id = str(uuid.uuid4())
        state = ClarificationState(
            id=clarification_id,
            original_question=original_question.strip(),
            clarification_type=clarification_type,
            created_at=now,
            expires_at=now + self.ttl_seconds,
            attempts=0,
            is_processing=False
        )

        with self._lock:
            self._cleanup_expired_locked(now)
            self._store[clarification_id] = state

        return clarification_id

    def get(self, clarification_id: str) -> Optional[ClarificationState]:
        """
        Recupera el estado de una aclaración sin modificar su estado ni eliminarla.
        Si ha expirado, la descarta y retorna None.
        """
        if not clarification_id or not isinstance(clarification_id, str):
            return None

        now = time.time()
        with self._lock:
            state = self._store.get(clarification_id)
            if not state:
                return None
            if now > state.expires_at:
                del self._store[clarification_id]
                return None
            return state

    def acquire_for_processing(self, clarification_id: str) -> Tuple[bool, Optional[ClarificationState], str]:
        """
        Intenta adquirir de forma exclusiva la aclaración para procesar una respuesta.
        Protege frente a peticiones simultáneas sobre el mismo clarificationId.
        
        Retorna:
            (True, state, "OK") si se adquirió con éxito.
            (False, None, "ALREADY_PROCESSING") si otra petición ya la está procesando.
            (False, None, "NOT_FOUND_OR_EXPIRED") si no existe o ya expiró.
        """
        if not clarification_id or not isinstance(clarification_id, str):
            return False, None, "NOT_FOUND_OR_EXPIRED"

        now = time.time()
        with self._lock:
            state = self._store.get(clarification_id)
            if not state:
                return False, None, "NOT_FOUND_OR_EXPIRED"

            if now > state.expires_at:
                del self._store[clarification_id]
                return False, None, "NOT_FOUND_OR_EXPIRED"

            if state.is_processing:
                return False, None, "ALREADY_PROCESSING"

            # Marcar como en procesamiento
            state.is_processing = True
            return True, state, "OK"

    def record_failed_attempt(self, clarification_id: str) -> Tuple[int, bool]:
        """
        Operación estrictamente atómica bajo un único Lock:
        1. Libera el cerrojo de procesamiento (is_processing = False).
        2. Incrementa el contador de intentos fallidos.
        3. Si los intentos alcanzan max_attempts (3), expira y elimina el registro inmediatamente.
        
        Retorna: (intentos_actuales: int, sesión_expirada: bool)
        """
        if not clarification_id or not isinstance(clarification_id, str):
            return 0, True

        now = time.time()
        with self._lock:
            state = self._store.get(clarification_id)
            if not state:
                return 0, True

            if now > state.expires_at:
                del self._store[clarification_id]
                return 0, True

            # Liberar concurrencia e incrementar intentos de forma atómica
            state.is_processing = False
            state.attempts += 1

            if state.attempts >= self.max_attempts:
                del self._store[clarification_id]
                return state.attempts, True

            return state.attempts, False

    def release_processing(self, clarification_id: str) -> bool:
        """
        Libera la bandera de procesamiento si la ejecución de la consulta
        (Groq o PostgreSQL) falla, permitiendo al usuario reintentar.
        """
        if not clarification_id:
            return False

        with self._lock:
            state = self._store.get(clarification_id)
            if state:
                state.is_processing = False
                return True
            return False

    def remove(self, clarification_id: str) -> bool:
        """
        Elimina definitivamente una aclaración resuelta tras el éxito confirmado
        de la generación y ejecución de la consulta.
        """
        if not clarification_id:
            return False

        with self._lock:
            if clarification_id in self._store:
                del self._store[clarification_id]
                return True
            return False

    def cleanup_expired(self) -> int:
        """Purga explícitamente todas las sesiones expiradas."""
        now = time.time()
        with self._lock:
            return self._cleanup_expired_locked(now)

    def clear_all(self):
        """Limpia todo el almacén (utilidad para suites de prueba)."""
        with self._lock:
            self._store.clear()


# Instancia singleton predeterminada
clarification_store = ClarificationStore()
