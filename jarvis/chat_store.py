"""Thread-safe persistent local chat history store for Jarvis API mode."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any


class ChatStore:
    """Stores conversations atomically in a local JSON file."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._chats: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._chats = []
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._chats = raw
                elif isinstance(raw, dict) and isinstance(raw.get("chats"), list):
                    self._chats = raw["chats"]
                else:
                    self._chats = []
            except Exception:
                self._chats = []

    def _save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
            payload = json.dumps({"chats": self._chats}, indent=2, ensure_ascii=False)
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, self.path)

    def _find(self, chat_id: str) -> dict[str, Any] | None:
        for chat in self._chats:
            if chat.get("id") == chat_id:
                return chat
        return None

    def list_chats(self) -> list[dict[str, Any]]:
        """Return chat summaries sorted newest-first by updated_at."""
        with self._lock:
            ordered = sorted(
                self._chats,
                key=lambda c: float(c.get("updated_at", 0.0)),
                reverse=True,
            )
            return [
                {
                    "id": str(c.get("id", "")),
                    "title": str(c.get("title", "New chat")),
                    "model": str(c.get("model", "gemini-3.5-flash-lite")),
                    "updated_at": float(c.get("updated_at", 0.0)),
                    "message_count": len(c.get("messages", [])),
                }
                for c in ordered
            ]

    def get_chat(self, chat_id: str) -> dict[str, Any] | None:
        """Return a deep copy of a full chat including messages, or None."""
        with self._lock:
            chat = self._find(chat_id)
            return copy.deepcopy(chat) if chat is not None else None

    def create_chat(self, title: str = "New chat", model: str = "gemini-3.5-flash-lite") -> dict[str, Any]:
        """Create and persist a new empty chat."""
        now = time.time()
        chat: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "title": str(title or "New chat"),
            "model": str(model or "gemini-3.5-flash-lite"),
            "created_at": now,
            "updated_at": now,
            "messages": [],
        }
        with self._lock:
            self._chats.insert(0, chat)
            self._save()
            return copy.deepcopy(chat)

    def append_message(self, chat_id: str, role: str, text: str) -> dict[str, Any]:
        """Append a message to a chat, auto-titling from the first user prompt."""
        with self._lock:
            chat = self._find(chat_id)
            if chat is None:
                raise KeyError(f"Chat not found: {chat_id}")
            clean_role = "model" if role in ("model", "assistant") else "user"
            msg = {"role": clean_role, "text": str(text)}
            chat.setdefault("messages", []).append(msg)
            chat["updated_at"] = time.time()

            if clean_role == "user" and chat.get("title", "New chat") == "New chat":
                compact_title = " ".join(str(text).strip().split())
                if compact_title:
                    chat["title"] = (
                        compact_title[:41] + "..." if len(compact_title) > 44 else compact_title
                    )

            self._save()
            return copy.deepcopy(chat)

    def update_chat_model(self, chat_id: str, model: str) -> None:
        with self._lock:
            chat = self._find(chat_id)
            if chat is not None:
                chat["model"] = str(model)
                self._save()

    def ensure_agent_conversation_id(self, chat_id: str) -> tuple[str, bool]:
        """Return (agent_conversation_id, created_new) persisted on the chat."""
        with self._lock:
            chat = self._find(chat_id)
            if chat is None:
                raise KeyError(f"Chat not found: {chat_id}")
            existing = str(chat.get("agent_conversation_id") or "").strip()
            if len(existing) >= 32:
                return existing, False
            new_id = str(uuid.uuid4())
            chat["agent_conversation_id"] = new_id
            self._save()
            return new_id, True

    def delete_chat(self, chat_id: str) -> bool:
        """Delete a chat by id. Returns True if removed."""
        with self._lock:
            before = len(self._chats)
            self._chats = [c for c in self._chats if c.get("id") != chat_id]
            if len(self._chats) != before:
                self._save()
                return True
            return False

    def to_gemini_contents(self, chat_id: str) -> list[dict[str, Any]]:
        """Convert a chat's stored messages into Gemini REST API contents format."""
        with self._lock:
            chat = self._find(chat_id)
            if chat is None:
                return []
            out: list[dict[str, Any]] = []
            for m in chat.get("messages", []):
                role = "model" if m.get("role") in ("model", "assistant") else "user"
                text = str(m.get("text", ""))
                if text:
                    out.append({"role": role, "parts": [{"text": text}]})
            return out
