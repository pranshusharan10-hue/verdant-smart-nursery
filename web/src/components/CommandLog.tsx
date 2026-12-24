import { formatUtcTime, humanizeCode, zoneLabel } from "../format";
import type { CommandRecord } from "../types";
import { CommandStatusBadge } from "./StatusBadges";

export function CommandLog({
  commands,
  emptyLabel = "No commands issued yet.",
}: {
  commands: CommandRecord[];
  emptyLabel?: string;
}) {
  if (commands.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-[#D1C9BA] bg-[#FBF9F5] px-4 py-6 text-center text-sm text-[#6C7066]">
        {emptyLabel}
      </div>
    );
  }

  return (
    <div
      tabIndex={0}
      role="region"
      aria-label="Command history table"
      className="overflow-x-auto rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1C462F]/40"
    >
      <table className="w-full min-w-[540px] border-collapse text-left text-xs">
        <thead>
          <tr className="border-b border-[#E4DFD4] text-[11px] font-semibold uppercase tracking-wide text-[#6C7066]">
            <th className="py-2 pr-3">Time</th>
            <th className="py-2 pr-3">Zone</th>
            <th className="py-2 pr-3">Action</th>
            <th className="py-2 pr-3">Status</th>
            <th className="py-2 pr-3">Reason</th>
            <th className="py-2 text-right">Duplicates</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[#F0EDE5]">
          {commands.map((cmd) => (
            <tr key={cmd.command_id} className="hover:bg-[#FBF9F5]">
              <td className="py-2.5 pr-3 text-[#6C7066] tabular-nums whitespace-nowrap">
                {formatUtcTime(cmd.issued_at)}
              </td>
              <td className="py-2.5 pr-3 font-medium text-[#143322]">
                {zoneLabel(cmd.zone)}
              </td>
              <td className="py-2.5 pr-3 text-[#17281E]">
                <span className="font-medium">{humanizeCode(cmd.action)}</span>
                {Object.keys(cmd.params).length > 0 && (
                  <span className="ml-1.5 text-[11px] text-[#6C7066] tabular-nums">
                    {JSON.stringify(cmd.params)}
                  </span>
                )}
              </td>
              <td className="py-2.5 pr-3">
                <CommandStatusBadge status={cmd.status} />
              </td>
              <td className="py-2.5 pr-3 text-[#4E564F]">
                {cmd.reason ? humanizeCode(cmd.reason) : "—"}
              </td>
              <td className="py-2.5 text-right text-[#6C7066] tabular-nums">
                {cmd.duplicate_count}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
