import {
  getKnowledgeIndexStats,
  searchKnowledgeBase,
  syncKnowledgeIndex,
} from "../server/search.js";
import type { KnowledgeDomain } from "../shared/types.js";

const VALID_DOMAINS = new Set<KnowledgeDomain>([
  "all",
  "investing",
  "daily-life",
  "learning",
  "reading",
  "work",
  "fitness",
  "life",
  "docs",
  "root",
]);

function printUsage() {
  console.log(`Usage:
  pnpm --dir dashboard kb "<query>" [options]

Options:
  --domain <name>   Filter domain: all | investing | daily-life | learning | reading | work | fitness | life | docs | root
  --limit <n>       Max chunks to return (default: 8, max: 50)
  --full            Print full Markdown chunk content instead of compact snippet
  --json            Print raw JSON payload
  --stats           Show index statistics across domains
  --rebuild         Force full FTS5 index rebuild before searching
  -h, --help        Show this help message`);
}

function main() {
  const args = process.argv.slice(2);
  let domain: KnowledgeDomain = "all";
  let limit = 8;
  let full = false;
  let asJson = false;
  let showStats = false;
  let forceRebuild = false;
  const queryParts: string[] = [];

  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === "-h" || arg === "--help") {
      printUsage();
      return;
    }
    if (arg === "--domain" && args[i + 1]) {
      const candidate = args[i + 1] as KnowledgeDomain;
      if (!VALID_DOMAINS.has(candidate)) {
        console.error(`[kb-search] Invalid domain "${candidate}".`);
        process.exit(1);
      }
      domain = candidate;
      i++;
    } else if (arg === "--limit" && args[i + 1]) {
      const parsed = Number(args[i + 1]);
      if (!Number.isNaN(parsed) && parsed > 0) {
        limit = parsed;
      }
      i++;
    } else if (arg === "--full") {
      full = true;
    } else if (arg === "--json") {
      asJson = true;
    } else if (arg === "--stats") {
      showStats = true;
    } else if (arg === "--rebuild") {
      forceRebuild = true;
    } else {
      queryParts.push(arg);
    }
  }

  // Always keep derived SQLite index fresh against latest Markdown edits (incremental mtime check takes ~5-15ms)
  const syncInfo = syncKnowledgeIndex({ forceRebuild });

  if (showStats && queryParts.length === 0) {
    const stats = getKnowledgeIndexStats();
    if (asJson) {
      console.log(JSON.stringify({ sync: syncInfo, stats }, null, 2));
      return;
    }
    console.log(
      `[kb-search] Indexed ${stats.totalFiles} files / ${stats.totalChunks} chunks (sync: ${syncInfo.updated} updated, ${syncInfo.removed} removed in ${syncInfo.tookMs}ms)`
    );
    for (const row of stats.byDomain) {
      console.log(`  - ${row.domain.padEnd(12)} ${String(row.files).padStart(4)} files  ${String(row.chunks).padStart(5)} chunks`);
    }
    return;
  }

  const query = queryParts.join(" ").trim();
  if (!query) {
    printUsage();
    return;
  }

  const result = searchKnowledgeBase({ query, domain, limit });
  if (asJson) {
    console.log(JSON.stringify(result, null, 2));
    return;
  }

  console.log(
    `[kb-search] query="${result.query}" domain=${result.domain} -> ${result.totalHits} hits (${result.tookMs}ms, showing ${result.hits.length} of ${result.stats.totalChunks} indexed chunks)\n`
  );

  if (result.hits.length === 0) {
    console.log("No matching chunks found.");
    return;
  }

  result.hits.forEach((hit, idx) => {
    console.log(
      `${idx + 1}. [${hit.domain}] ${hit.docTitle} (score ${hit.score})`
    );
    console.log(`   path: ${hit.relPath}:${hit.startLine}-${hit.endLine}`);
    console.log(`   section: ${hit.headingPath}`);
    if (full) {
      const indented = hit.content
        .split("\n")
        .map((line) => `   | ${line}`)
        .join("\n");
      console.log(`   content:\n${indented}\n`);
    } else {
      console.log(`   snippet: ${hit.snippet}\n`);
    }
  });
}

main();
