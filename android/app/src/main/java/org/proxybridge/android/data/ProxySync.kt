package org.proxybridge.android.data

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.temporal.ChronoUnit

/**
 * Proxy list sync between the devices of one license (owner, 13.12): proxies added on the PC show up here
 * and back, deletions and renames too. The server merges by "last change wins" per proxy; this side keeps
 * when each proxy was changed here (AppConfig.syncStamps) and what was deleted (AppConfig.syncDeleted).
 */
object ProxySync {
    private val lock = Mutex()
    private var soon: Job? = null

    private fun nowIso(): String = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString()

    /** Stamps the proxies added or renamed by this change and remembers the deleted ones. */
    fun stamp(prev: AppConfig, next: AppConfig): AppConfig {
        val before = prev.proxies.associate { it.url to it.label }
        val after = next.proxies.associate { it.url to it.label }
        if (before == after) return next
        val now = nowIso()
        val stamps = next.syncStamps.toMutableMap()
        val deleted = next.syncDeleted.toMutableMap()
        for ((url, label) in after) {
            if (!before.containsKey(url) || before[url] != label) {
                stamps[url] = now
                deleted.remove(url)
            }
        }
        for (url in before.keys) {
            if (after.containsKey(url)) continue
            deleted[url] = now
            stamps.remove(url)
        }
        return next.copy(syncStamps = stamps, syncDeleted = deleted)
    }

    /** Sync a moment after a local change, so several quick edits go in one request. */
    fun schedule(scope: CoroutineScope, context: Context, version: String) {
        soon?.cancel()
        soon = scope.launch {
            delay(2000)
            run(context, version)
        }
    }

    suspend fun run(context: Context, version: String) = lock.withLock {
        val c = ConfigStore.current
        if (c.license.key.isBlank()) return@withLock
        val sentLive = c.proxies.map { it.url }
        val sentDeleted = c.syncDeleted.toMap()
        val items = JSONArray()
        for (p in c.proxies) {
            items.put(JSONObject().put("url", p.url).put("label", p.label).put("source", "")
                .put("updated_at", c.syncStamps[p.url] ?: "").put("deleted", false))
        }
        for ((url, at) in sentDeleted) items.put(JSONObject().put("url", url).put("updated_at", at).put("deleted", true))
        val result = LicenseApi.syncProxies(context, c.license.key, version, items) ?: return@withLock
        apply(result, sentLive, sentDeleted)
    }

    private fun apply(result: JSONObject, sentLive: List<String>, sentDeleted: Map<String, String>) {
        val ignored = mutableSetOf<String>()
        result.optJSONArray("ignored")?.let { for (i in 0 until it.length()) ignored += it.optString(i) }
        data class Item(val url: String, val label: String, val stamp: String)
        val server = mutableListOf<Item>()
        result.optJSONArray("items")?.let { arr ->
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                if (o.optBoolean("deleted")) continue
                val url = o.optString("url").trim()
                if (url.isNotEmpty()) server += Item(url, o.optString("label").trim(), o.optString("updated_at"))
            }
        }
        // the core takes only the canonical URL; another device may keep the spelling the user typed
        fun canon(url: String) = ProxyParser.parse(url)?.url()
        val liveCanon = server.mapNotNull { canon(it.url) }.toSet()
        ConfigStore.updateFromSync { c ->
            // another device switched the protocol or got a new password: the entry keeps its id, so the
            // rules follow the proxy instead of falling back to a direct connection
            val taken = c.proxies.map { it.url }.toMutableSet()
            val followed = c.proxies.map { p ->
                if (p.url in liveCanon || p.url !in sentLive || p.url in ignored) return@map p
                val mine = ProxyParser.parse(p.url) ?: return@map p
                val next = liveCanon.firstOrNull { it !in taken && ProxyParser.parse(it)?.sameEndpoint(mine) == true } ?: return@map p
                taken += next
                p.copy(url = next, check = null)
            }
            var proxies = followed.filter { p -> p.url in liveCanon || p.url !in sentLive || p.url in ignored }
            var nextId = c.nextProxyId
            val stamps = c.syncStamps.toMutableMap()
            for (s in server) {
                val url = canon(s.url) ?: continue
                val existing = proxies.firstOrNull { it.url == url }
                proxies = if (existing == null) {
                    proxies + ProxyEntry(nextId++, url, s.label)
                } else if (existing.label != s.label) {
                    proxies.map { if (it.id == existing.id) it.copy(label = s.label) else it }
                } else proxies
                if (s.stamp.isNotEmpty()) stamps[url] = s.stamp
            }
            stamps.keys.retainAll(proxies.map { it.url }.toSet())
            val deleted = c.syncDeleted.filter { (url, at) -> sentDeleted[url] != at }
            c.copy(proxies = proxies, nextProxyId = nextId, syncStamps = stamps, syncDeleted = deleted)
        }
    }
}
