import hashlib

import psycopg

from pr_agent.domain.models import Lesson, LessonSource


class PostgresMemoryStore:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def add(self, content: str, source: LessonSource, source_key: str) -> bool:
        normalized = " ".join(content.split())
        if not normalized:
            return False
        fingerprint = hashlib.sha256(normalized.casefold().encode()).hexdigest()
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                INSERT INTO memories (content, fingerprint, source, source_key)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (fingerprint) DO NOTHING
                RETURNING id
                """,
                (normalized, fingerprint, source, source_key),
            ).fetchone()
        return row is not None

    def list(self) -> list[Lesson]:
        with psycopg.connect(self._database_url) as connection:
            rows = connection.execute(
                "SELECT id, content, source FROM memories ORDER BY id"
            ).fetchall()
        return [self._lesson(row) for row in rows]

    def remove(self, lesson_id: int) -> bool:
        with psycopg.connect(self._database_url) as connection:
            result = connection.execute("DELETE FROM memories WHERE id = %s", (lesson_id,))
        return result.rowcount == 1

    def agents_md(self) -> str:
        lessons = self.list()[-30:]
        if not lessons:
            return ""
        entries = "\n".join(f"- [{lesson.id}] {lesson.content}" for lesson in lessons)
        return f"# Learned review lessons\n\n{entries}"

    @staticmethod
    def _lesson(row: tuple[object, ...]) -> Lesson:
        lesson_id, content, source = row
        if (
            not isinstance(lesson_id, int)
            or not isinstance(content, str)
            or source not in {"seed", "edit", "rejection"}
        ):
            raise TypeError(f"Invalid memory row: {row!r}")
        if source == "seed":
            lesson_source: LessonSource = "seed"
        elif source == "edit":
            lesson_source = "edit"
        elif source == "rejection":
            lesson_source = "rejection"
        else:
            raise TypeError(f"Invalid memory source: {source!r}")
        return Lesson(lesson_id, content, lesson_source)
