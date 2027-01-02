# Changelog

All notable changes to this integration are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2027-01-02

### Added

- **Search** in the media browser and with the `media_player.search_media`
  action. It finds titles in the opened folder or, started on the collection,
  in the whole collection, including the movies inside a movie series.
- **Next and previous** on the media player skip to the next or previous
  chapter while a movie or episode is playing. They do not switch to another
  episode.

### Changed

- The README describes the installation by searching in the Marketplace, in
  addition to adding the custom repository, and lists all sensors and the
  subtitles select entity.
- Development: automated tests were added and ruff was updated to `>=0.17.8`.

### Fixed

- The media player failed to set up, including local control, when the stored
  collection credentials were rejected at startup (for example after a password
  change). Only the collection is unavailable now.
- The whole integration failed to set up while the R_volution cloud was
  unreachable. The player is now set up independently of the cloud, and the
  collection is added as soon as the login succeeds.
- Browsing the collection failed with an unexpected error when the R_volution
  server did not answer. The media browser now shows a clear error message.
- The media player offered to set a repeat mode, which always failed because the
  player has no command for it. The current repeat mode is still shown.
- Muting an already muted player switched the sound on again, and vice versa.
- The volume was cut off instead of rounded, e.g. 29 % was sent as 28 %.
- The login to the collection was not repeated after a server error, so the
  collection was missing until the integration was reloaded.
- The firmware version stayed "Unknown" if the player was off while Home
  Assistant started. It is now also updated after a firmware update.
- Playing or browsing a malformed media ID now shows a clear error message.
- A changed certificate of the collection server is now also reported when it is
  first noticed while loading an image.
- The integration needed the package `async_timeout` without declaring it. It no
  longer uses the package.
- A start refused by the player was only reported as "Unknown error". The message
  now contains the player's error code, and the log has the full answer.
- A refused start made the media player show "idle" although a media started
  before was still about to begin.

## [0.2.0] - 2026-12-20

### Added

- **Media sensors** for the playing movie or episode: media type (movie/episode),
  series, season, episode, release date, rating, directors and cast. The full
  cast list is available as the `actors` attribute (not stored in the recorder).
- **Playback sensors**: length, position, remaining time, progress and end time.
  The end time is only set while playing (not while paused) and is rounded to
  the minute, which makes it a good trigger for automations.
- **Technical sensors**: video resolution, video codec, HDR format, frame rate,
  active audio track, current bitrate and the playing file name (diagnostic).
- **Subtitles select entity** to choose a subtitle track or turn subtitles off
  while a file plays. The integration checks the player status after each change.
- The media player reports **buffering** while a started media is still loading,
  instead of showing the previous title.
- A **repair issue** is raised when the certificate of the R_volution collection
  server changes. The player keeps working; only the collection is unavailable
  until the integration is updated.
- The **poster** is used as media image when no background image exists.

### Changed

- **Audio tracks** (sound mode) are read from the player status, so they are
  available for every file, not only for media reported by R_Video. Tracks are
  labelled like `DEU · Dolby Digital · 5.1`; tracks with the same label are
  numbered so the right one is selected.
- **Starting a video** first stops the current playback and waits until the
  player has ended it. If R_Video answers slowly, the integration no longer
  presses Home and restarts R_Video; the media player shows buffering until the
  media starts.
- **Setup** no longer sends the Home command to the player. The setup form asks
  to switch the player on and press Home on its remote, because the player only
  reports all required data from its own interface. If the data is missing, a
  clear error explains what to do.
- The **API key** field in the options is a password field.
- The collection client and image downloads use Home Assistant's shared HTTP
  session.
- Brand icons moved to `custom_components/r_volution_player/brand/`.
- Development requirement: ruff updated to `>=0.17.6`.

### Fixed

- The title of the previously played movie was shown after starting a new one,
  or the media content id (`Movie/…`) was shown instead of the title.
- Opening a movie collection (film series) in the media browser failed with
  "Unsupported media type: playlist".
- "Server disconnected" from R_Video after starting a video was reported as an
  unexpected error, although the video starts. Real failures now show a clear
  error message.
- Setup or reconfigure failed with an unknown error when the player did not
  report its serial number.
- Background images failed to load; images from the R_volution CDN are now
  requested via HTTPS, with the poster as fallback.

### Security

- TLS certificate verification is enabled for all R_volution cloud hosts. The
  collection API server presents a self-signed certificate for a different host
  name, so it is pinned by its SHA-256 fingerprint instead of disabling
  verification. Connections to the player in the local network are unchanged.
- Image URLs are logged without their query string, so the collection `AuthKey`
  and `ApiKey` no longer end up in the log.

## Earlier versions

See the [GitHub releases](https://github.com/volkerrichert/ha_r_volution_player/releases)
for versions up to 0.1.1.

[Unreleased]: https://github.com/volkerrichert/ha_r_volution_player/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/volkerrichert/ha_r_volution_player/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/volkerrichert/ha_r_volution_player/compare/v0.1.1...v0.2.0
