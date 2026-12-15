import React from "react";
import { Job } from "../types/job";
import { ExternalLink, Bookmark, MapPin, Clock, Laptop } from "lucide-react";
import {
  cleanJobText,
  formatPostingTime,
  formatLocation,
  formatWorkMode,
  calculateRelevanceScore,
  normalizeJobUrl,
} from "../utils/jobUtils";

interface JobCardProps {
  job: Job;
  isSaved: boolean;
  onToggleSave: (job: Job) => void;
  onSelect: (job: Job) => void;
  searchQuery?: string;
  selectedSkills?: string[];
  selectedRole?: string;
  viewMode?: "list" | "grid";
  density?: "comfortable" | "compact";
  index?: number;
}

export const JobCard: React.FC<JobCardProps> = ({
  job,
  isSaved,
  onToggleSave,
  onSelect,
  searchQuery = "",
  selectedSkills = [],
  selectedRole = "all",
  viewMode = "list",
  density = "comfortable",
  index = 0,
}) => {
  const relevance = calculateRelevanceScore(job, searchQuery, selectedSkills, selectedRole);

  // Deterministic warm editorial monogram tones
  const getCompanyColor = (name: string) => {
    const tints = [
      "bg-brand-accentSoft text-brand-primary border-brand-primary/20",
      "bg-stone-500/10 text-stone-700 dark:text-stone-300 border-stone-500/20",
      "bg-amber-600/10 text-amber-800 dark:text-amber-300 border-amber-600/20",
      "bg-emerald-700/10 text-emerald-800 dark:text-emerald-300 border-emerald-700/20",
      "bg-slate-500/10 text-slate-700 dark:text-slate-300 border-slate-500/20",
    ];
    let hash = 0;
    for (let i = 0; i < (name || "").length; i++) {
      hash = (hash << 5) - hash + name.charCodeAt(i);
      hash |= 0;
    }
    return tints[Math.abs(hash) % tints.length];
  };

  const initial = job.company_name ? job.company_name.charAt(0).toUpperCase() : "C";
  const cleanSummary = cleanJobText(job.summary || `${job.title} at ${job.company_name}`);
  const cleanTitle = cleanJobText(job.title);
  const locationDisplay = formatLocation(job.city, job.location_raw);
  const workModeDisplay = formatWorkMode(job.work_mode);
  const timeDisplay = formatPostingTime(job.posted_at, job.age_hours);
  const safeApplyUrl = normalizeJobUrl(job.job_url);

  const isCompact = density === "compact";
  const isList = viewMode === "list";

  const saveButton = (
    <button
      type="button"
      onClick={() => onToggleSave(job)}
      className={`p-2 rounded-[8px] btn-tactile transition-colors ${
        isSaved
          ? "bg-brand-accentSoft text-brand-primary"
          : "text-brand-muted hover:text-brand-text hover:bg-brand-elevated"
      }`}
      title={isSaved ? "Remove from pipeline" : "Save to my pipeline"}
      aria-label={isSaved ? "Unsave job" : "Save job"}
    >
      <Bookmark className={`w-4 h-4 ${isSaved ? "fill-brand-primary text-brand-primary" : ""}`} />
    </button>
  );

  const detailsButton = (
    <button
      type="button"
      onClick={() => onSelect(job)}
      className="text-brand-secondary hover:text-brand-text font-medium px-2.5 py-2 rounded-[8px] hover:bg-brand-elevated text-xs transition-colors whitespace-nowrap btn-tactile"
    >
      Details
    </button>
  );

  const applyButton = (
    <a
      href={safeApplyUrl}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-[8px] bg-brand-primary hover:bg-brand-hover text-white dark:text-[#10231C] font-semibold text-xs shadow-sm btn-tactile whitespace-nowrap"
    >
      <span>Apply</span>
      <ExternalLink className="w-3.5 h-3.5" />
    </a>
  );

  const relevanceButton = (
    <button
      type="button"
      onClick={() => onSelect(job)}
      className="text-[11px] font-mono tabular-nums text-brand-muted hover:text-brand-primary transition-colors whitespace-nowrap"
      title="Relevance match — open details for breakdown"
    >
      {relevance.score}% match
    </button>
  );

  if (isList) {
    return (
      <article
        style={{ "--stagger-index": index } as React.CSSProperties}
        className={`card-enter bg-brand-surface rounded-[14px] border border-brand-border hover:border-brand-primary/40 job-card-interactive group relative ${
          isCompact ? "px-4 py-3" : "px-4 py-4 sm:px-5 sm:py-4"
        }`}
      >
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 sm:gap-5">
          {/* Primary Content Column */}
          <div className="min-w-0 flex-1">
            {/* Company Identity Line */}
            <div className="flex items-start gap-2.5 mb-1.5">
              <div
                className={`rounded-lg border flex items-center justify-center font-bold flex-shrink-0 ${getCompanyColor(
                  job.company_name || ""
                )} ${isCompact ? "w-7 h-7 text-xs" : "w-8 h-8 text-xs"}`}
                aria-hidden="true"
              >
                {initial}
              </div>

              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <h3 className="text-sm font-semibold text-brand-text leading-snug group-hover:text-brand-primary transition-colors">
                    {job.company_name}
                  </h3>
                  {job.is_fresh_24h && (
                    <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono font-medium bg-brand-accentSoft text-brand-primary">
                      24h
                    </span>
                  )}
                  <span className="text-brand-muted text-xs" aria-hidden="true">·</span>
                  <span className="font-mono text-[11px] text-brand-muted uppercase tracking-wide">
                    {job.ats_provider || "Direct"}
                  </span>
                  <span className="text-brand-muted text-xs" aria-hidden="true">·</span>
                  <span className="text-xs text-brand-secondary">{job.role_label || "Engineering"}</span>
                </div>
              </div>
            </div>

            {/* Job Title — wraps naturally without unnecessary truncation */}
            <h2
              onClick={() => onSelect(job)}
              className={`font-semibold text-brand-text group-hover:text-brand-primary transition-colors cursor-pointer leading-snug ${
                isCompact ? "text-sm sm:text-[15px] mb-1.5" : "text-[15px] sm:text-base mb-2"
              }`}
            >
              {cleanTitle}
            </h2>

            {/* Experience / Location / Work Arrangement / Time */}
            <div className={`flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-brand-secondary ${isCompact ? "mb-1.5" : "mb-2.5"}`}>
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
                <span>{job.experience_level || "Any experience"}</span>
              </span>
              <span className="text-brand-muted" aria-hidden="true">·</span>
              <span className="inline-flex items-center gap-1">
                <MapPin className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
                <span>{locationDisplay}</span>
              </span>
              <span className="text-brand-muted" aria-hidden="true">·</span>
              <span className="inline-flex items-center gap-1">
                <Laptop className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
                <span>{workModeDisplay}</span>
              </span>
              <span className="text-brand-muted" aria-hidden="true">·</span>
              <span className="font-mono text-[11px] text-brand-muted tabular-nums">{timeDisplay}</span>
              <span className="text-brand-muted" aria-hidden="true">·</span>
              {relevanceButton}
            </div>

            {/* Summary (Comfortable only) */}
            {!isCompact && (
              <p className="text-xs text-brand-secondary line-clamp-2 leading-relaxed mb-2.5 max-w-3xl">
                {cleanSummary}
              </p>
            )}

            {/* Skills */}
            {job.skills && job.skills.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {job.skills.slice(0, isCompact ? 4 : 5).map((skill) => (
                  <span
                    key={skill}
                    className="text-[11px] font-mono font-medium px-2 py-0.5 rounded-md bg-brand-secondarySurface dark:bg-brand-elevated text-brand-secondary"
                  >
                    {skill}
                  </span>
                ))}
                {job.skills.length > (isCompact ? 4 : 5) && (
                  <span className="text-[11px] font-mono text-brand-muted px-1 py-0.5">
                    +{job.skills.length - (isCompact ? 4 : 5)}
                  </span>
                )}
              </div>
            )}
          </div>

          {/* Right Action Column */}
          <div className="flex sm:flex-col items-center sm:items-end justify-between sm:justify-start gap-2 pt-2.5 sm:pt-0 border-t sm:border-t-0 border-brand-borderSubtle flex-shrink-0">
            <div className="flex items-center gap-1.5">
              {saveButton}
              {detailsButton}
              {applyButton}
            </div>
          </div>
        </div>
      </article>
    );
  }

  // 2-column Grid Card Layout
  return (
    <article
      style={{ "--stagger-index": index } as React.CSSProperties}
      className={`card-enter bg-brand-surface rounded-[14px] border border-brand-border hover:border-brand-primary/40 job-card-interactive flex flex-col justify-between group h-full relative ${
        isCompact ? "p-3.5 sm:p-4" : "p-4 sm:p-5"
      }`}
    >
      <div>
        {/* Header: Full Company Identity & Quiet Save */}
        <div className={`flex items-start justify-between gap-2.5 ${isCompact ? "mb-2" : "mb-3"}`}>
          <div className="flex items-start gap-2.5 min-w-0">
            <div
              className={`rounded-lg border flex items-center justify-center font-bold flex-shrink-0 ${getCompanyColor(
                job.company_name || ""
              )} ${isCompact ? "w-8 h-8 text-xs" : "w-9 h-9 text-xs"}`}
              aria-hidden="true"
            >
              {initial}
            </div>

            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <h3 className="text-sm font-semibold text-brand-text leading-snug group-hover:text-brand-primary transition-colors">
                  {job.company_name}
                </h3>
                {job.is_fresh_24h && (
                  <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono font-medium bg-brand-accentSoft text-brand-primary">
                    24h
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-1.5 mt-0.5 text-xs text-brand-secondary">
                <span className="font-mono text-[11px] text-brand-muted uppercase tracking-wide">
                  {job.ats_provider || "Direct"}
                </span>
                <span className="text-brand-muted" aria-hidden="true">·</span>
                <span>{job.role_label || "Engineering"}</span>
              </div>
            </div>
          </div>

          <div className="flex items-center flex-shrink-0">
            {saveButton}
          </div>
        </div>

        {/* Job Title — wraps naturally */}
        <h2
          onClick={() => onSelect(job)}
          className={`font-semibold text-brand-text group-hover:text-brand-primary transition-colors cursor-pointer leading-snug ${
            isCompact ? "text-sm mb-2" : "text-base mb-2.5"
          }`}
        >
          {cleanTitle}
        </h2>

        {/* Metadata */}
        <div className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-brand-secondary ${isCompact ? "mb-2" : "mb-3"}`}>
          <span className="inline-flex items-center gap-1">
            <Clock className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
            <span>{job.experience_level || "Any experience"}</span>
          </span>
          <span className="text-brand-muted" aria-hidden="true">·</span>
          <span className="inline-flex items-center gap-1">
            <MapPin className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
            <span>{locationDisplay}</span>
          </span>
          <span className="text-brand-muted" aria-hidden="true">·</span>
          <span className="inline-flex items-center gap-1">
            <Laptop className="w-3.5 h-3.5 text-brand-muted flex-shrink-0" />
            <span>{workModeDisplay}</span>
          </span>
        </div>

        {/* Summary (Comfortable only) */}
        {!isCompact && (
          <p className="text-xs text-brand-secondary line-clamp-2 leading-relaxed mb-3">
            {cleanSummary}
          </p>
        )}

        {/* Skills */}
        {job.skills && job.skills.length > 0 && (
          <div className={`flex flex-wrap gap-1.5 ${isCompact ? "mb-2.5" : "mb-4"}`}>
            {job.skills.slice(0, isCompact ? 3 : 4).map((skill) => (
              <span
                key={skill}
                className="text-[11px] font-mono font-medium px-2 py-0.5 rounded-md bg-brand-secondarySurface dark:bg-brand-elevated text-brand-secondary"
              >
                {skill}
              </span>
            ))}
            {job.skills.length > (isCompact ? 3 : 4) && (
              <span className="text-[11px] font-mono text-brand-muted px-1.5 py-0.5">
                +{job.skills.length - (isCompact ? 3 : 4)}
              </span>
            )}
          </div>
        )}
      </div>

      {/* Card Footer */}
      <div className="pt-3 border-t border-brand-borderSubtle flex items-center justify-between gap-2 text-xs mt-auto">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-brand-muted font-mono text-[11px] tabular-nums whitespace-nowrap">{timeDisplay}</span>
          <span className="text-brand-muted" aria-hidden="true">·</span>
          {relevanceButton}
        </div>

        <div className="flex items-center gap-1.5 flex-shrink-0">
          {detailsButton}
          {applyButton}
        </div>
      </div>
    </article>
  );
};
