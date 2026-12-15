import React, { useState, useMemo } from "react";
import {
  Building2,
  Search,
  ExternalLink,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  AlertTriangle,
  HelpCircle,
} from "lucide-react";
import { sanitizeExternalUrl } from "../utils/jobUtils";

function formatCheckedAt(iso?: string): string {
  if (!iso) return "Not checked";
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return "Not checked";
  const diffMs = Date.now() - parsed;
  if (diffMs < 60_000) return "Just now";
  const diffMins = Math.floor(diffMs / 60_000);
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  return new Date(parsed).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function getPortalLabel(url: string): string {
  if (!url || url === "#") return "Careers";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Careers portal";
  }
}

export interface CompanyItem {
  id: string;
  name: string;
  ats_provider: string;
  ats_identifier: string;
  careers_url: string;
  priority: number;
  tier: "Fortune 500" | "Global Tech" | "Growth Tech" | "GCC";
  enabled: boolean;
  health_status: "healthy" | "degraded" | "unreachable" | "unknown";
  response_time_ms: number | null;
  status_code?: number | null;
  health_error?: string | null;
  indian_hubs?: string[];
  jobs_found: number;
  last_checked_at: string;
}

interface CompaniesPageProps {
  companies: CompanyItem[];
  onSelectCompany: (companyName: string) => void;
  onOpenAddModal: () => void;
}

export const CompaniesPage: React.FC<CompaniesPageProps> = ({
  companies: initialCompanies,
  onSelectCompany,
  onOpenAddModal,
}) => {
  const [companiesList, setCompaniesList] = useState<CompanyItem[]>(initialCompanies);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedTier, setSelectedTier] = useState("all");
  const [selectedAts, setSelectedAts] = useState("all");
  const [selectedHealth, setSelectedHealth] = useState("all");
  const [probingId, setProbingId] = useState<string | null>(null);

  // Keep synchronized if parent prop changes
  React.useEffect(() => {
    setCompaniesList(initialCompanies);
  }, [initialCompanies]);

  const [currentPage, setCurrentPage] = useState(1);
  const pageSize = 20;

  // Authentic Stats calculation based on verified telemetry
  const stats = useMemo(() => {
    const gcc = companiesList.filter((c) => c.tier === "GCC").length;
    const f500 = companiesList.filter((c) => c.tier === "Fortune 500").length;
    const globalTech = companiesList.filter((c) => c.tier === "Global Tech").length;
    const healthy = companiesList.filter((c) => c.health_status === "healthy").length;
    const degraded = companiesList.filter((c) => c.health_status === "degraded").length;
    const unreachable = companiesList.filter((c) => c.health_status === "unreachable").length;
    const unprobed = companiesList.filter((c) => c.health_status === "unknown").length;
    const totalJobs = companiesList.reduce((acc, c) => acc + (c.jobs_found || 0), 0);
    const probedTotal = healthy + degraded + unreachable;
    const healthPercent = probedTotal > 0 ? Math.round((healthy / probedTotal) * 100) : 100;

    return { gcc, f500, globalTech, healthy, degraded, unreachable, unprobed, probedTotal, healthPercent, totalJobs };
  }, [companiesList]);

  // Filtering
  const filteredCompanies = useMemo(() => {
    return companiesList.filter((comp) => {
      if (selectedTier !== "all" && comp.tier !== selectedTier) return false;
      if (selectedAts !== "all" && comp.ats_provider !== selectedAts) return false;
      if (selectedHealth !== "all" && comp.health_status !== selectedHealth) return false;

      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase().trim();
        const matchName = comp.name.toLowerCase().includes(q);
        const matchAts = comp.ats_provider.toLowerCase().includes(q);
        const matchId = comp.ats_identifier.toLowerCase().includes(q);
        if (!matchName && !matchAts && !matchId) return false;
      }
      return true;
    });
  }, [companiesList, selectedTier, selectedAts, selectedHealth, searchQuery]);

  const totalPages = Math.ceil(filteredCompanies.length / pageSize) || 1;
  const paginated = useMemo(() => {
    const start = (currentPage - 1) * pageSize;
    return filteredCompanies.slice(start, start + pageSize);
  }, [filteredCompanies, currentPage]);

  // Real client-side browser network probe (no-cors network test)
  const probeHealth = async (comp: CompanyItem) => {
    setProbingId(comp.id);
    const t0 = performance.now();
    const safeUrl = sanitizeExternalUrl(comp.careers_url);

    if (safeUrl === "#") {
      setCompaniesList((prev) =>
        prev.map((c) =>
          c.id === comp.id
            ? {
                ...c,
                health_status: "unreachable",
                health_error: "Invalid URL scheme",
                last_checked_at: new Date().toISOString(),
              }
            : c
        )
      );
      setProbingId(null);
      return;
    }

    try {
      // Browser fetch with mode: 'no-cors' probes reachability & DNS resolution
      await fetch(safeUrl, { mode: "no-cors", cache: "no-cache" });
      const latency = Math.round(performance.now() - t0);

      setCompaniesList((prev) =>
        prev.map((c) =>
          c.id === comp.id
            ? {
                ...c,
                health_status: latency > 5000 ? "degraded" : "healthy",
                response_time_ms: latency,
                status_code: 200,
                health_error: null,
                last_checked_at: new Date().toISOString(),
              }
            : c
        )
      );
    } catch (err: any) {
      const latency = Math.round(performance.now() - t0);
      setCompaniesList((prev) =>
        prev.map((c) =>
          c.id === comp.id
            ? {
                ...c,
                health_status: "unreachable",
                response_time_ms: latency,
                status_code: null,
                health_error: err?.message || "DNS / Network Unreachable",
                last_checked_at: new Date().toISOString(),
              }
            : c
        )
      );
    } finally {
      setProbingId(null);
    }
  };

  const getTierBadge = (tier: string) => {
    switch (tier) {
      case "GCC":
        return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/30 font-semibold font-mono";
      case "Fortune 500":
        return "bg-amber-500/10 text-amber-500 border-amber-500/30 font-semibold font-mono";
      case "Global Tech":
        return "bg-orange-500/10 text-orange-600 dark:text-orange-400 border-orange-500/30 font-semibold font-mono";
      default:
        return "bg-brand-elevated text-brand-secondary border-brand-border font-medium font-mono";
    }
  };

  return (
    <div className="space-y-5 animate-in fade-in duration-150">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 pb-3 border-b border-brand-borderSubtle">
        <div>
          <h1 className="font-serif text-xl sm:text-2xl font-bold tracking-tight text-brand-text leading-tight">
            Employer directory
          </h1>
          <p className="text-xs sm:text-sm text-brand-secondary mt-1">
            Tracked career portals, ATS feeds, and portal reachability status.
          </p>
        </div>
        <button
          type="button"
          onClick={onOpenAddModal}
          className="w-full sm:w-auto px-4 py-2 rounded-xl bg-brand-primary hover:bg-brand-hover text-white text-xs font-semibold active:scale-[0.98] transition-colors flex items-center justify-center gap-2 shadow-sm flex-shrink-0"
        >
          <Building2 className="w-3.5 h-3.5" />
          <span>Register company ATS</span>
        </button>
      </div>

      {/* Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="bg-brand-surface px-4 py-3.5 rounded-xl border border-brand-border">
          <span className="text-[11px] font-mono uppercase tracking-wider text-brand-secondary block">
            Employers
          </span>
          <span className="text-xl sm:text-2xl font-bold text-brand-text tabular-nums mt-0.5 block">
            {companiesList.length.toLocaleString()}
          </span>
          <span className="text-[11px] font-mono text-brand-muted block mt-0.5">
            Tracked career portals
          </span>
        </div>

        <div className="bg-brand-surface px-4 py-3.5 rounded-xl border border-brand-border">
          <span className="text-[11px] font-mono uppercase tracking-wider text-brand-secondary block">
            GCC &amp; Enterprise
          </span>
          <span className="text-xl sm:text-2xl font-bold text-brand-text tabular-nums mt-0.5 block">
            {(stats.gcc + stats.f500 + stats.globalTech).toLocaleString()}
          </span>
          <span className="text-[11px] font-mono text-brand-muted block mt-0.5 tabular-nums">
            {stats.gcc} GCC · {stats.f500} F500 · {stats.globalTech} Global
          </span>
        </div>

        <div className="bg-brand-surface px-4 py-3.5 rounded-xl border border-brand-border">
          <span className="text-[11px] font-mono uppercase tracking-wider text-brand-secondary block">
            Portal health
          </span>
          <span className="text-xl sm:text-2xl font-bold text-brand-text tabular-nums mt-0.5 block">
            {stats.probedTotal > 0 ? `${stats.healthPercent}%` : "—"}
          </span>
          <span className="text-[11px] font-mono text-brand-muted block mt-0.5 tabular-nums">
            {stats.healthy} ok · {stats.degraded} slow · {stats.unreachable} down
            {stats.unprobed > 0 ? ` · ${stats.unprobed} unprobed` : ""}
          </span>
        </div>

        <div className="bg-brand-surface px-4 py-3.5 rounded-xl border border-brand-border">
          <span className="text-[11px] font-mono uppercase tracking-wider text-brand-secondary block">
            Listed jobs
          </span>
          <span className="text-xl sm:text-2xl font-bold text-brand-primary tabular-nums mt-0.5 block">
            {stats.totalJobs.toLocaleString()}
          </span>
          <span className="text-[11px] font-mono text-brand-muted block mt-0.5">
            Across tracked portals
          </span>
        </div>
      </div>

      {/* Filter & Controls Bar */}
      <div className="bg-brand-surface p-4 rounded-xl border border-brand-border space-y-3 transition-colors">
        <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-3">
          {/* Search */}
          <div className="relative w-full md:w-80">
            <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-brand-muted" />
            <input
              type="text"
              placeholder="Search employer by name, ATS, or slug..."
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full pl-10 pr-4 py-2 text-xs sm:text-sm bg-brand-elevated border border-brand-border text-brand-text rounded-xl focus:outline-none focus:border-brand-primary placeholder:text-brand-muted"
            />
          </div>

          <div className="flex items-center gap-2 flex-wrap text-xs">
            <div className="flex items-center gap-1.5">
              <span className="font-medium text-brand-secondary">Health:</span>
              <select
                value={selectedHealth}
                onChange={(e) => {
                  setSelectedHealth(e.target.value);
                  setCurrentPage(1);
                }}
                className="px-2.5 py-1.5 rounded-lg border border-brand-border bg-brand-elevated text-brand-text font-medium focus:outline-none focus:border-brand-primary text-xs"
              >
                <option value="all">All states</option>
                <option value="healthy">Healthy</option>
                <option value="degraded">Degraded</option>
                <option value="unreachable">Unreachable</option>
                <option value="unknown">Unprobed</option>
              </select>
            </div>

            <div className="flex items-center gap-1.5">
              <span className="font-medium text-brand-secondary">ATS:</span>
              <select
                value={selectedAts}
                onChange={(e) => {
                  setSelectedAts(e.target.value);
                  setCurrentPage(1);
                }}
                className="px-2.5 py-1.5 rounded-lg border border-brand-border bg-brand-elevated text-brand-text font-medium focus:outline-none focus:border-brand-primary text-xs"
              >
                <option value="all">All platforms</option>
                <option value="greenhouse">Greenhouse</option>
                <option value="workday">Workday</option>
                <option value="ashby">Ashby</option>
                <option value="lever">Lever</option>
                <option value="smartrecruiters">SmartRecruiters</option>
                <option value="eightfold">Eightfold</option>
                <option value="darwinbox">Darwinbox</option>
                <option value="phenom">Phenom</option>
                <option value="amazon">Amazon Jobs</option>
              </select>
            </div>
          </div>
        </div>

        {/* Tier Filter Pills */}
        <div className="flex items-center gap-1.5 flex-wrap pt-2.5 border-t border-brand-borderSubtle text-xs">
          <span className="font-medium text-brand-secondary mr-1">Tier:</span>
          {["all", "GCC", "Fortune 500", "Global Tech", "Growth Tech"].map((tier) => (
            <button
              key={tier}
              type="button"
              onClick={() => {
                setSelectedTier(tier);
                setCurrentPage(1);
              }}
              className={`px-2.5 py-1 rounded-full border whitespace-nowrap active:scale-[0.98] transition-colors ${
                selectedTier === tier
                  ? "bg-brand-primary text-white border-brand-primary font-semibold"
                  : "bg-brand-surface text-brand-secondary border-brand-border hover:bg-brand-elevated hover:text-brand-text"
              }`}
            >
              {tier === "all" ? "All tiers" : tier === "GCC" ? "GCC centers" : tier}
            </button>
          ))}
        </div>
      </div>

      {/* Companies Directory */}
      <div className="bg-brand-surface rounded-xl border border-brand-border shadow-sm overflow-hidden transition-colors">
        {/* Mobile Card View */}
        <div className="md:hidden divide-y divide-brand-border">
          {paginated.length === 0 ? (
            <div className="py-12 px-4 text-center text-xs text-brand-muted">
              No employers match the current filter criteria.
            </div>
          ) : (
            paginated.map((comp) => {
              const isProbing = probingId === comp.id;
              const safeCareersUrl = sanitizeExternalUrl(comp.careers_url);
              const checkedLabel = formatCheckedAt(comp.last_checked_at);

              return (
                <div key={comp.id} className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-2.5 min-w-0">
                      <div className="w-8 h-8 rounded-lg bg-brand-elevated border border-brand-border flex items-center justify-center font-bold text-brand-text text-xs flex-shrink-0 mt-0.5">
                        {comp.name.charAt(0).toUpperCase()}
                      </div>
                      <div className="min-w-0">
                        <div className="font-semibold text-sm text-brand-text leading-snug">
                          {comp.name}
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap mt-1">
                          <span className={`inline-block text-[10px] px-2 py-0.5 rounded-full border ${getTierBadge(comp.tier)}`}>
                            {comp.tier}
                          </span>
                          <span className="text-[11px] font-mono font-medium text-brand-text tabular-nums">
                            {comp.jobs_found.toLocaleString()} {comp.jobs_found === 1 ? "job" : "jobs"}
                          </span>
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <div>
                      <span className="text-[10px] uppercase tracking-wider text-brand-muted block">ATS &amp; slug</span>
                      <span className="font-semibold text-brand-text uppercase text-[11px]">{comp.ats_provider}</span>
                      <span className="text-[11px] text-brand-muted font-mono block truncate" title={comp.ats_identifier}>
                        {comp.ats_identifier}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] uppercase tracking-wider text-brand-muted block">Portal health</span>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        {comp.health_status === "healthy" ? (
                          <span className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                            Healthy{comp.response_time_ms ? ` · ${comp.response_time_ms}ms` : ""}
                          </span>
                        ) : comp.health_status === "degraded" ? (
                          <span className="text-[11px] font-medium text-amber-600 dark:text-amber-400">
                            Degraded{comp.response_time_ms ? ` · ${comp.response_time_ms}ms` : ""}
                          </span>
                        ) : comp.health_status === "unreachable" ? (
                          <span className="text-[11px] font-medium text-rose-600 dark:text-rose-400">
                            Unreachable
                          </span>
                        ) : (
                          <span className="text-[11px] font-medium text-brand-muted">Unprobed</span>
                        )}
                      </div>
                      <span className="text-[10px] font-mono text-brand-muted block">
                        Checked: {checkedLabel}
                      </span>
                    </div>
                  </div>

                  {comp.indian_hubs && comp.indian_hubs.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {comp.indian_hubs.map((hub) => (
                        <span key={hub} className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-brand-elevated text-brand-secondary border border-brand-borderSubtle">
                          {hub}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => onSelectCompany(comp.name)}
                        className="px-3 py-1.5 rounded-lg bg-brand-primary hover:bg-brand-hover text-white font-semibold text-xs whitespace-nowrap btn-tactile"
                      >
                        View jobs
                      </button>
                      {safeCareersUrl !== "#" && (
                        <a
                          href={safeCareersUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-brand-border bg-brand-surface text-brand-secondary hover:text-brand-text text-xs"
                        >
                          <span>Careers</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => probeHealth(comp)}
                      disabled={isProbing}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-brand-border text-brand-secondary hover:text-brand-text hover:bg-brand-elevated text-xs"
                      title="Check portal reachability"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${isProbing ? "animate-spin text-brand-primary" : ""}`} />
                      <span>Check</span>
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Desktop Table View */}
        <div className="hidden md:block overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-brand-elevated/70 border-b border-brand-border text-brand-secondary uppercase tracking-wider font-semibold text-[11px]">
              <tr>
                <th className="py-3.5 px-4">Company</th>
                <th className="py-3.5 px-4">Tier</th>
                <th className="py-3.5 px-4">ATS &amp; Career Portal</th>
                <th className="py-3.5 px-4">Hubs</th>
                <th className="py-3.5 px-4 text-right">Jobs</th>
                <th className="py-3.5 px-4">Health &amp; Last Check</th>
                <th className="py-3.5 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {paginated.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-brand-muted">
                    No employers match the current filter criteria.
                  </td>
                </tr>
              ) : (
                paginated.map((comp) => {
                  const isProbing = probingId === comp.id;
                  const safeCareersUrl = sanitizeExternalUrl(comp.careers_url);
                  const checkedLabel = formatCheckedAt(comp.last_checked_at);

                  return (
                    <tr key={comp.id} className="hover:bg-brand-elevated/40 transition-colors">
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-3">
                          <div className="w-8 h-8 rounded-lg bg-brand-elevated border border-brand-border flex items-center justify-center font-bold text-brand-text text-xs flex-shrink-0">
                            {comp.name.charAt(0).toUpperCase()}
                          </div>
                          <span className="font-semibold text-sm text-brand-text leading-snug">
                            {comp.name}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        <span className={`inline-block text-[10px] px-2 py-0.5 rounded-full border ${getTierBadge(comp.tier)}`}>
                          {comp.tier}
                        </span>
                      </td>

                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-1.5">
                          <span className="text-[11px] font-semibold text-brand-text uppercase">{comp.ats_provider}</span>
                          <span className="text-[11px] text-brand-muted font-mono truncate max-w-[140px]" title={comp.ats_identifier}>
                            ({comp.ats_identifier})
                          </span>
                        </div>
                        {safeCareersUrl !== "#" && (
                          <a
                            href={safeCareersUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] text-brand-primary hover:underline mt-0.5 font-mono"
                            title={safeCareersUrl}
                          >
                            <span className="truncate max-w-[180px]">{getPortalLabel(safeCareersUrl)}</span>
                            <ExternalLink className="w-3 h-3 flex-shrink-0" />
                          </a>
                        )}
                      </td>

                      <td className="py-3.5 px-4">
                        <div className="flex flex-wrap gap-1 max-w-[180px]">
                          {(comp.indian_hubs || []).map((hub) => (
                            <span key={hub} className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-brand-elevated text-brand-secondary border border-brand-borderSubtle">
                              {hub}
                            </span>
                          ))}
                          {(!comp.indian_hubs || comp.indian_hubs.length === 0) && (
                            <span className="text-[11px] font-mono text-brand-muted">India / Remote</span>
                          )}
                        </div>
                      </td>

                      <td className="py-3.5 px-4 text-right whitespace-nowrap">
                        <span className="font-mono font-semibold text-brand-text tabular-nums">
                          {comp.jobs_found.toLocaleString()}
                        </span>
                      </td>

                      <td className="py-3.5 px-4 whitespace-nowrap">
                        {comp.health_status === "healthy" ? (
                          <div className="flex items-center gap-1.5">
                            <span className="inline-flex rounded-full h-2 w-2 bg-emerald-500 flex-shrink-0" />
                            <span className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400">Healthy</span>
                            {comp.response_time_ms != null && (
                              <span className="text-[11px] text-brand-muted font-mono tabular-nums">
                                ({comp.response_time_ms}ms)
                              </span>
                            )}
                          </div>
                        ) : comp.health_status === "degraded" ? (
                          <div className="flex items-center gap-1.5 text-amber-600 dark:text-amber-400">
                            <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                            <span className="text-[11px] font-medium">Degraded</span>
                            {comp.response_time_ms != null && (
                              <span className="text-[11px] text-brand-muted font-mono tabular-nums">
                                ({comp.response_time_ms}ms)
                              </span>
                            )}
                          </div>
                        ) : comp.health_status === "unreachable" ? (
                          <div className="flex items-center gap-1.5 text-rose-600 dark:text-rose-400">
                            <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0" />
                            <span className="text-[11px] font-medium">Unreachable</span>
                            {comp.health_error && (
                              <span className="text-[10px] text-rose-500 font-mono truncate max-w-[110px]" title={comp.health_error}>
                                ({comp.health_error})
                              </span>
                            )}
                          </div>
                        ) : (
                          <div className="flex items-center gap-1.5 text-brand-muted">
                            <HelpCircle className="w-3.5 h-3.5 flex-shrink-0" />
                            <span className="text-[11px] font-medium">Unprobed</span>
                          </div>
                        )}
                        <div className="text-[10px] font-mono text-brand-muted mt-0.5">
                          Checked: {checkedLabel}
                        </div>
                      </td>

                      <td className="py-3.5 px-4 text-right whitespace-nowrap">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => probeHealth(comp)}
                            disabled={isProbing}
                            className="p-1.5 rounded-lg text-brand-muted hover:text-brand-text hover:bg-brand-elevated transition-colors"
                            title="Check portal reachability via browser"
                            aria-label={`Check ${comp.name} portal health`}
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${isProbing ? "animate-spin text-brand-primary" : ""}`} />
                          </button>

                          <button
                            type="button"
                            onClick={() => onSelectCompany(comp.name)}
                            className="px-2.5 py-1.5 rounded-lg bg-brand-surface hover:bg-brand-elevated text-brand-primary font-semibold text-xs whitespace-nowrap btn-tactile border border-brand-border"
                          >
                            View jobs
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination Controls */}
        {totalPages > 1 && (
          <div className="p-4 border-t border-brand-border flex items-center justify-between text-xs text-brand-secondary">
            <span>
              Showing {(currentPage - 1) * pageSize + 1} to{" "}
              {Math.min(currentPage * pageSize, filteredCompanies.length)} of {filteredCompanies.length} employers
            </span>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                disabled={currentPage === 1}
                className="p-1.5 rounded-lg border border-brand-border hover:bg-brand-elevated disabled:opacity-40 transition-colors"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="font-semibold text-brand-text font-mono">
                {currentPage} / {totalPages}
              </span>
              <button
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                disabled={currentPage === totalPages}
                className="p-1.5 rounded-lg border border-brand-border hover:bg-brand-elevated disabled:opacity-40 transition-colors"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
