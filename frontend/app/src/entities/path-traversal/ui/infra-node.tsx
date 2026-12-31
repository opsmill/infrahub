import { Handle, type NodeProps, Position } from "@xyflow/react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";

import { getKindColor } from "./get-kind-color";

export type InfraNodeData = {
  label: string;
  kind: string;
  nodeId: string;
  isSource?: boolean;
  isDestination?: boolean;
  highlighted?: boolean;
  direction?: "LR" | "TB";
};

export function InfraNode({ data }: NodeProps) {
  const objectUrls = useObjectUrls();

  // React Flow's NodeProps uses a generic Record<string, unknown> for data.
  // The `as` assertion is the standard xyflow pattern since NodeProps.data
  // cannot be narrowed via type guards at the component boundary.
  const nodeData = data as InfraNodeData;
  const isSource = nodeData.isSource;
  const isDestination = nodeData.isDestination;
  const direction = nodeData.direction ?? "LR";
  const navigate = useNavigate();
  const [showTooltip, setShowTooltip] = useState(false);

  const targetPosition = direction === "TB" ? Position.Top : Position.Left;
  const sourcePosition = direction === "TB" ? Position.Bottom : Position.Right;

  function handleClick() {
    const url = objectUrls.details(nodeData.kind, nodeData.nodeId);
    navigate(url);
  }

  const kindColor = getKindColor(nodeData.kind);
  const isEndpoint = isSource || isDestination;

  let borderClass = "";
  let bgClass = "bg-input";
  let borderStyle: string | undefined;

  if (isSource) {
    borderClass = "border-emerald-500 dark:border-emerald-400";
    bgClass = "bg-emerald-50 dark:bg-emerald-400/15";
  } else if (isDestination) {
    borderClass = "border-orange-500 dark:border-orange-400";
    bgClass = "bg-orange-50 dark:bg-orange-400/15";
  } else {
    borderStyle = kindColor;
    if (nodeData.highlighted) bgClass = "bg-blue-50 dark:bg-blue-400/15";
  }

  const dimmed = !nodeData.highlighted && !isEndpoint;

  return (
    <div
      className={`relative max-w-55 min-w-37.5 cursor-pointer rounded-lg border-2 px-3 py-2 text-center shadow-sm transition-all hover:shadow-md ${borderClass} ${bgClass}
        ${dimmed ? "opacity-40" : ""}
      `}
      style={borderStyle ? { borderColor: borderStyle } : undefined}
      onClick={handleClick}
      onMouseEnter={() => setShowTooltip(true)}
      onMouseLeave={() => setShowTooltip(false)}
    >
      <Handle type="target" position={targetPosition} className="!bg-subtle-muted" />

      {/* Endpoint badge */}
      {isSource && (
        <div className="absolute -top-2.5 left-1/2 -translate-x-1/2 rounded-full bg-emerald-500 px-2 py-0.5 text-xxs leading-none font-bold text-white">
          SOURCE
        </div>
      )}
      {isDestination && (
        <div className="absolute -top-2.5 left-1/2 -translate-x-1/2 rounded-full bg-orange-500 px-2 py-0.5 text-xxs leading-none font-bold text-white">
          DEST
        </div>
      )}

      <div className="mt-1 truncate text-sm font-medium">{nodeData.label}</div>
      <div className="truncate text-xxs text-foreground-muted">{nodeData.kind}</div>

      <Handle type="source" position={sourcePosition} className="!bg-subtle-muted" />

      {showTooltip && (
        <div className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 -translate-x-1/2 rounded-md border bg-popover px-3 py-2 text-left whitespace-nowrap shadow-lg backdrop-blur-lg">
          <div className="text-sm font-medium">{nodeData.label}</div>
          <div className="text-xs text-foreground-muted">{nodeData.kind}</div>
          <div className="mt-1 font-mono text-xxs text-subtle-muted">{nodeData.nodeId}</div>
          <div className="mt-1 text-xxs text-accent">Click to open details</div>
        </div>
      )}
    </div>
  );
}
