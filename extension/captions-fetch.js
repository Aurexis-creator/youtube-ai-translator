/**
 * YouTube AI Translator — in-browser caption fetcher (content script).
 *
 * Why this exists: a Python backend that asks YouTube for captions is often
 * blocked ("RequestBlocked": datacenter/VPN/mobile IPs, no cookies). The
 * browser tab is already a trusted YouTube client, so we fetch the
 * transcript from here (same-origin, with the viewer's cookies) and hand
 * the timed lines to the backend, which only translates them.
 *
 * Strategy (first that works wins):
 *   1. The "Show transcript" panel endpoint  (youtubei/v1/get_transcript)
 *   2. The caption track of the ANDROID player response (timedtext XML)
 *
 * Output: rows of [startMs, endMs, text].
 */

(() => {
  if (typeof window !== 'undefined' && window.__yaiCaptionsLoaded) return;
  if (typeof window !== 'undefined') window.__yaiCaptionsLoaded = true;

  /* ---------------------------------------------------------- pure helpers */

  function decodeEntities(text) {
    const named = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
    return String(text).replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (match, body) => {
      if (body[0] === '#') {
        const code = body[1].toLowerCase() === 'x' ? parseInt(body.slice(2), 16) : parseInt(body.slice(1), 10);
        return Number.isFinite(code) ? String.fromCodePoint(code) : match;
      }
      const value = named[body.toLowerCase()];
      return value === undefined ? match : value;
    });
  }

  function cleanLine(text) {
    return decodeEntities(decodeEntities(text)).replace(/\s+/g, ' ').trim();
  }

  /** Collect every transcriptSegmentRenderer anywhere in a get_transcript response. */
  function parseTranscriptResponse(data) {
    const rows = [];
    const seen = new Set();
    (function walk(node) {
      if (!node || typeof node !== 'object' || seen.has(node)) return;
      seen.add(node);
      if (Array.isArray(node)) {
        node.forEach(walk);
        return;
      }
      const seg = node.transcriptSegmentRenderer;
      if (seg) {
        const start = Number(seg.startMs);
        const end = Number(seg.endMs);
        const snippet = seg.snippet || {};
        const text = cleanLine(
          snippet.simpleText || (snippet.runs || []).map((run) => run.text || '').join(''),
        );
        if (text && Number.isFinite(start)) {
          rows.push([start, Number.isFinite(end) && end > start ? end : start + 2000, text]);
        }
        return;
      }
      Object.values(node).forEach(walk);
    })(data);
    rows.sort((a, b) => a[0] - b[0]);
    return rows;
  }

  /** Parse YouTube timedtext XML (`<text start="1.2" dur="3">...</text>`). */
  function parseTimedTextXml(xml) {
    const rows = [];
    const re = /<text\b([^>]*)>([\s\S]*?)<\/text>/g;
    let match;
    while ((match = re.exec(xml)) !== null) {
      const attrs = match[1];
      const start = /start="([\d.]+)"/.exec(attrs);
      if (!start) continue;
      const dur = /dur="([\d.]+)"/.exec(attrs);
      const text = cleanLine(match[2].replace(/<[^>]+>/g, ''));
      if (!text) continue;
      const startMs = parseFloat(start[1]) * 1000;
      const endMs = startMs + (dur ? parseFloat(dur[1]) * 1000 : 2000);
      rows.push([startMs, endMs, text]);
    }
    return rows;
  }

  /** Prefer manual English, then auto English, then the first track. */
  function pickTrack(tracks, languages) {
    if (!tracks || !tracks.length) return null;
    for (const lang of languages) {
      const manual = tracks.find((t) => t.languageCode === lang && t.kind !== 'asr');
      if (manual) return manual;
    }
    for (const lang of languages) {
      const auto = tracks.find((t) => t.languageCode === lang);
      if (auto) return auto;
    }
    return tracks[0];
  }

  /* ------------------------------------------------------------- network */

  async function fetchWatchHtml(videoId) {
    const res = await fetch(`https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`, {
      credentials: 'include',
    });
    if (!res.ok) throw new Error(`watch page HTTP ${res.status}`);
    return res.text();
  }

  function grab(html, regex) {
    const m = regex.exec(html);
    return m ? m[1] : null;
  }

  async function viaTranscriptPanel(html) {
    const params = grab(html, /"getTranscriptEndpoint":\{"params":"([^"]+)"/);
    if (!params) throw new Error('no transcript panel for this video');
    const apiKey = grab(html, /"INNERTUBE_API_KEY":"([^"]+)"/);
    const clientVersion =
      grab(html, /"INNERTUBE_CONTEXT_CLIENT_VERSION":"([^"]+)"/) || '2.20250101.00.00';
    const url =
      'https://www.youtube.com/youtubei/v1/get_transcript?prettyPrint=false' +
      (apiKey ? `&key=${encodeURIComponent(apiKey)}` : '');
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        context: { client: { clientName: 'WEB', clientVersion, hl: 'en', gl: 'US' } },
        params,
      }),
    });
    if (!res.ok) throw new Error(`get_transcript HTTP ${res.status}`);
    const rows = parseTranscriptResponse(await res.json());
    if (!rows.length) throw new Error('transcript panel returned no lines');
    return rows;
  }

  async function viaAndroidTrack(videoId, html, languages) {
    const apiKey = grab(html, /"INNERTUBE_API_KEY":"([^"]+)"/);
    const url =
      'https://www.youtube.com/youtubei/v1/player?prettyPrint=false' +
      (apiKey ? `&key=${encodeURIComponent(apiKey)}` : '');
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        context: { client: { clientName: 'ANDROID', clientVersion: '20.10.38', hl: 'en', gl: 'US' } },
        videoId,
      }),
    });
    if (!res.ok) throw new Error(`player HTTP ${res.status}`);
    const data = await res.json();
    const tracks =
      data && data.captions && data.captions.playerCaptionsTracklistRenderer
        ? data.captions.playerCaptionsTracklistRenderer.captionTracks
        : null;
    const track = pickTrack(tracks, languages);
    if (!track || !track.baseUrl) throw new Error('no caption tracks');
    const xmlRes = await fetch(track.baseUrl.replace(/&fmt=\w+/, ''), { credentials: 'include' });
    if (!xmlRes.ok) throw new Error(`timedtext HTTP ${xmlRes.status}`);
    const rows = parseTimedTextXml(await xmlRes.text());
    if (!rows.length) throw new Error('timedtext was empty');
    return rows;
  }

  /** Fetch caption rows for ``videoId`` from inside the YouTube page. */
  async function fetchCues(videoId, languages = ['en']) {
    const html = await fetchWatchHtml(videoId);
    const errors = [];
    try {
      return await viaTranscriptPanel(html);
    } catch (err) {
      errors.push(`panel: ${err.message}`);
    }
    try {
      return await viaAndroidTrack(videoId, html, languages);
    } catch (err) {
      errors.push(`track: ${err.message}`);
    }
    throw new Error(errors.join('; '));
  }

  const api = { fetchCues, parseTranscriptResponse, parseTimedTextXml, pickTrack, decodeEntities };
  if (typeof window !== 'undefined') window.YAICaptions = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
