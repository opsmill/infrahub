interface MermaidDiagramErrorProps {
  message: string;
  code: string;
}

export function MermaidDiagramError({ message, code }: MermaidDiagramErrorProps) {
  return (
    <div>
      <div className="rounded-md bg-danger-surface p-2 font-mono text-sm whitespace-pre-wrap text-danger">
        {message}
      </div>
      <pre>
        <code>{code}</code>
      </pre>
    </div>
  );
}
