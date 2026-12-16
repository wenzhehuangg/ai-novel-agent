import { useEffect, useRef } from "react";
import { EditorState } from "@codemirror/state";
import { EditorView, keymap, placeholder } from "@codemirror/view";
import { history, historyKeymap, defaultKeymap } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";

export function Editor({
  value,
  onChange,
  onSelect,
}: {
  value: string;
  onChange: (text: string) => void;
  onSelect: (range: [number, number] | null) => void;
}) {
  const host = useRef<HTMLDivElement>(null),
    view = useRef<EditorView | null>(null);
  const callbacks = useRef({ onChange, onSelect });
  callbacks.current = { onChange, onSelect };
  useEffect(() => {
    if (!host.current) return;
    view.current = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          history(),
          markdown(),
          EditorView.lineWrapping,
          keymap.of([...defaultKeymap, ...historyKeymap]),
          placeholder("从这里写下你的故事。所有内容都可以直接编辑。"),
          EditorView.contentAttributes.of({
            "aria-label": "正文编辑器",
            spellcheck: "false",
          }),
          EditorView.updateListener.of((update) => {
            if (update.docChanged)
              callbacks.current.onChange(update.state.doc.toString());
            if (update.selectionSet || update.docChanged) {
              const { from, to } = update.state.selection.main;
              const text = update.state.doc.toString();
              callbacks.current.onSelect(
                from === to
                  ? null
                  : [
                      Array.from(text.slice(0, from)).length,
                      Array.from(text.slice(0, to)).length,
                    ],
              );
            }
          }),
          EditorView.theme({
            "&": { height: "100%", background: "transparent" },
            ".cm-scroller": {
              overflow: "auto",
              fontFamily:
                '"Noto Serif SC", "Source Han Serif SC", SimSun, serif',
              fontSize: "17px",
              lineHeight: "2.05",
            },
            ".cm-content": { padding: "26px 36px 100px", minHeight: "420px" },
            "&.cm-focused": { outline: "none" },
            ".cm-line": { padding: "0" },
            ".cm-selectionBackground": {
              backgroundColor: "#dbe7dd !important",
            },
          }),
        ],
      }),
    });
    return () => view.current?.destroy();
  }, []);
  useEffect(() => {
    const editor = view.current;
    if (editor && editor.state.doc.toString() !== value)
      editor.dispatch({
        changes: { from: 0, to: editor.state.doc.length, insert: value },
      });
  }, [value]);
  return <div className="editor-host" ref={host} />;
}
