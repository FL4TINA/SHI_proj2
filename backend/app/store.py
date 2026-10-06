"""대화 내역 임시 저장소(서버 메모리). 서버를 다시 켜면 사라진다.

TODO(DB 단계): PostgreSQL의 conversations / messages 테이블로 교체
"""

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class Conversation:
    id: int
    category: str | None
    created_at: datetime
    messages: list[dict] = field(default_factory=list)  # [{role: customer|owner, text}]


class ConversationStore:
    def __init__(self):
        self._conversations: dict[int, Conversation] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def create(self, category: str | None = None) -> int:
        with self._lock:
            conversation_id = self._next_id
            self._next_id += 1
            self._conversations[conversation_id] = Conversation(conversation_id, category, datetime.now(timezone.utc))
        return conversation_id

    def exists(self, conversation_id: int) -> bool:
        return conversation_id in self._conversations

    def add_message(self, conversation_id: int, role: str, text: str) -> None:
        with self._lock:
            self._conversations[conversation_id].messages.append({"role": role, "text": text})

    def recent_messages(self, conversation_id: int, turns: int = 3) -> list[dict]:
        """최근 N턴(고객 메시지 + 사장님 답장 한 쌍 = 1턴)."""
        return list(self._conversations[conversation_id].messages[-turns * 2:])
