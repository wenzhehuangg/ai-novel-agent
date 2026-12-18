import { lazy, Suspense } from "react";

const ReactMarkdown = lazy(() => import("react-markdown"));

export function MarkdownContent({
  text,
  className = "",
  allowImages = false,
}: {
  text: string;
  className?: string;
  allowImages?: boolean;
}) {
  if (!text.trim()) return null;
  return (
    <div className={`markdown-output ${className}`}>
      <Suspense fallback={null}>
        <ReactMarkdown
          skipHtml
          components={
            allowImages
              ? undefined
              : { img: ({ alt }) => (alt ? <span>{alt}</span> : null) }
          }
        >
          {text}
        </ReactMarkdown>
      </Suspense>
    </div>
  );
}

export function looksLikeStructuredOutput(text: string) {
  return /^\s*(?:\{|\[\s*(?:\{|\]|"|\d)|```json\b)/i.test(text);
}
