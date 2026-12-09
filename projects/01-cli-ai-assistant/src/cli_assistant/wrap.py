"""Word wrapping for streamed text.

A stream arrives in arbitrary pieces ("Tool cal", "ling is"), so nothing that prints piece
by piece can see whole words, and the terminal breaks lines wherever the column runs out.
WordWrapper holds back the word in progress and puts the line break before a word that
would not fit, never inside it.
"""

from rich.cells import cell_len


class WordWrapper:
    """Turns streamed pieces into text with line breaks only between words."""

    def __init__(self, width: int, column: int = 0) -> None:
        self.width = max(width, 1)
        self.column = column  # where the cursor is on the current line
        self._word = ""  # the word in progress, not printed yet

    def feed(self, text: str) -> str:
        """Return what can be printed now; the last, maybe unfinished, word waits."""
        out: list[str] = []
        for char in text:
            if char == "\n":
                out.append(self._emit_word())
                out.append("\n")
                self.column = 0
            elif char == " ":
                out.append(self._emit_word())
                if self.column >= self.width:  # the line is full: break instead of the space
                    out.append("\n")
                    self.column = 0
                else:
                    out.append(" ")
                    self.column += 1
            else:
                self._word += char
        return "".join(out)

    def flush(self) -> str:
        """Return the word still held back (call it when the stream ends)."""
        return self._emit_word()

    def reset(self, column: int = 0) -> None:
        """Something else printed a line: start counting from `column` again."""
        self._word = ""
        self.column = column

    def _emit_word(self) -> str:
        word, self._word = self._word, ""
        if not word:
            return ""
        size = cell_len(word)  # cells, not characters: emoji and CJK take two
        prefix = ""
        if self.column > 0 and self.column + size > self.width:
            prefix = "\n"
            self.column = 0
        # A word longer than the whole line cannot be saved: the terminal breaks it.
        self.column += size
        if self.column > self.width:
            self.column %= self.width
        return prefix + word
