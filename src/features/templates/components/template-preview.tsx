import type { ResearchTemplate } from "@/types";
import { templatePreviewSeed } from "../lib";

const accentColor: Record<ResearchTemplate["accent"], string> = {
  teal: "#0D9488",
  indigo: "#6366F1",
  amber: "#D97706",
  rose: "#E11D48",
  sky: "#0284C7",
};

export function TemplatePreview({ template }: { template: ResearchTemplate }) {
  const color = accentColor[template.accent];
  const seed = templatePreviewSeed(template);
  const shift = seed % 12;

  return (
    <div className="relative overflow-hidden rounded-lg border border-border bg-gradient-to-br from-muted/50 to-card">
      <svg
        viewBox="0 0 320 132"
        className="h-auto w-full"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <linearGradient id={`tpl-fade-${template.id}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.18" />
            <stop offset="100%" stopColor={color} stopOpacity="0.02" />
          </linearGradient>
        </defs>
        <rect width="320" height="132" fill={`url(#tpl-fade-${template.id})`} />

        {template.kind === "project" && (
          <g>
            <rect x="28" y="30" width="264" height="72" rx="10" fill="#fff" opacity="0.82" />
            <rect x="28" y="30" width="264" height="72" rx="10" fill="none" stroke={color} opacity="0.28" />
            <rect x="44" y="46" width="96" height="8" rx="4" fill={color} opacity="0.55" />
            <rect x="44" y="62" width="176" height="5" rx="2.5" fill={color} opacity="0.2" />
            <rect x="44" y="73" width="140" height="5" rx="2.5" fill={color} opacity="0.16" />
            <rect x="44" y="86" width={48 + shift} height="6" rx="3" fill={color} opacity="0.4" />
            <circle cx="270" cy="50" r="9" fill={color} opacity="0.16" />
            <circle cx="270" cy="50" r="4" fill={color} opacity="0.6" />
          </g>
        )}

        {template.kind === "notebook" && (
          <g>
            <rect x="52" y="24" width="104" height="86" rx="8" fill="#fff" opacity="0.78" />
            <rect x="164" y="34" width="104" height="76" rx="8" fill="#fff" opacity="0.9" />
            <rect x="164" y="34" width="104" height="76" rx="8" fill="none" stroke={color} opacity="0.28" />
            {[48, 60, 72, 84].map((y, index) => (
              <rect
                key={`a-${y}`}
                x="66"
                y={y}
                width={index === 0 ? 62 : 74 - index * 8}
                height="5"
                rx="2.5"
                fill={color}
                opacity={index === 0 ? 0.5 : 0.18}
              />
            ))}
            {[50, 62, 74, 86].map((y, index) => (
              <rect
                key={`b-${y}`}
                x="178"
                y={y}
                width={index === 0 ? 58 : 72 - index * 6}
                height="5"
                rx="2.5"
                fill={color}
                opacity={index === 0 ? 0.45 : 0.16}
              />
            ))}
          </g>
        )}

        {template.kind === "protocol" && (
          <g>
            <line x1="62" y1="30" x2="62" y2="106" stroke={color} strokeOpacity="0.25" strokeWidth="2" />
            {[40, 66, 92].map((y, index) => (
              <g key={y}>
                <circle cx="62" cy={y} r="9" fill="#fff" stroke={color} strokeOpacity="0.5" strokeWidth="2" />
                <text
                  x="62"
                  y={y + 3.5}
                  textAnchor="middle"
                  fontSize="9"
                  fontWeight="600"
                  fill={color}
                >
                  {index + 1}
                </text>
                <rect
                  x="84"
                  y={y - 8}
                  width={140 - index * 14 + shift}
                  height="6"
                  rx="3"
                  fill={color}
                  opacity="0.2"
                />
                <rect x="84" y={y + 3} width={88 - index * 8} height="4" rx="2" fill={color} opacity="0.12" />
              </g>
            ))}
          </g>
        )}

        {template.kind === "experiment" && (
          <g>
            <path
              d="M132 28h26v28l24 42a10 10 0 0 1-9 15h-56a10 10 0 0 1-9-15l24-42V28Z"
              fill="#fff"
              opacity="0.75"
            />
            <path
              d="M132 28h26v28l24 42a10 10 0 0 1-9 15h-56a10 10 0 0 1-9-15l24-42V28Z"
              fill="none"
              stroke={color}
              strokeOpacity="0.45"
              strokeWidth="2"
            />
            <path d="M126 74h38l16 28H110Z" fill={color} opacity="0.22" />
            <circle cx="140" cy="84" r="3" fill={color} opacity="0.5" />
            <circle cx="152" cy="92" r="2" fill={color} opacity="0.4" />
            <rect x="204" y="44" width="72" height="6" rx="3" fill={color} opacity="0.4" />
            <rect x="204" y="58" width="56" height="5" rx="2.5" fill={color} opacity="0.2" />
            <rect x="204" y="70" width="64" height="5" rx="2.5" fill={color} opacity="0.2" />
            <rect x="204" y="82" width="44" height="5" rx="2.5" fill={color} opacity="0.16" />
          </g>
        )}
      </svg>
    </div>
  );
}
