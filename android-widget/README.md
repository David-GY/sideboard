# Live leagues Android widget add-on

This Android library provides an optional **Sideboard Live Leagues** home-screen widget.
The existing Android host app is not stored in this repository. To add it, include
this directory as an Android library module in the host's Gradle settings and add
it as an app dependency, then rebuild and install the host app. Its manifest
merges the provider and Internet permission automatically. Requires Android 8+
and Android SDK 35 / compatible Android Gradle tooling. It is not a prebuilt APK.

The widget reads the public `liveLeagues` projection from `leagues.json`, with
`/api/clock?action=widget` as a fallback. Only source-confirmed, fresh live events
are shown; tapping a row opens its source and ↻ refreshes. Android's standard
widget update interval is 30 minutes (the host may request updates more often).
Stale data is not shown as live. This add-on does not modify the host's existing
widget; that host can instead render the same projection in its own RemoteViews.

To build the library independently, run `gradle assembleDebug` in this directory
with a compatible Gradle installation and Android SDK configured.
