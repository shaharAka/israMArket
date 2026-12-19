# Weekly creative references

The owner chooses up to five professional Instagram accounts on /instagram. The existing research job uses Meta Business Discovery for connected workspaces. Its latest snapshot supplies the newest linkable post published during the preceding seven days per selected account. A snapshot expires after seven days. No images, video or audio are fetched here. A post near the beginning of the source window can be almost fourteen days old at the end of the snapshot window. Account removal filters the weekly snapshot at read time. It does not erase history or rewrite existing posts.

The separate TikTok input is a reviewed, shared file at api/app/data/weekly_creative.json. No business needs to connect TikTok for these ideas. No production crawler or auto-publishing job is installed. The deployed API reads its packaged copy, so refreshing a local checkout alone will not update a running production server.

## Refresh the shared edition

1. Open [TikTok Creative Center](https://ads.tiktok.com/creative/creativeCenter/trends/video?region=US&period=7) in a browser. Confirm the displayed market and seven-day period. Rotate among available markets. Review relevant topics and compare views and engagement where public. Skip gated or unavailable data.
2. Record the actual observation date in Israel, market, topic, account if shown, displayed seven-day views, sponsorship status and the ranking URL. The ranking URL is a changing list. Preserve an original link in an additional post_url field if TikTok exposes one. The observation date is independent of the publication date. Deduplicate repeats across editions. Never renew a date solely to keep an old suggestion active.
3. Write one short Hebrew observation in evidence. Describe only what was actually visible. Use unknown for unclear sponsorship. A view count cannot establish local demand or return on ad spend. Do not include personal or workspace data or reproduce a creator's work.
4. For each relevant field in api/app/data/business_fields.json or nonprofit, include one original direction in adapt keyed by field, and a succinct reader version in he, en, ar and ru. Distinguish a borrowed structure from category evidence. Prefer a direct fit. Omit weak matches. Use an empty list if there are no current references.
5. Run the weekly inspiration tests, review the diff and ship via the normal release process. Entries expire after seven calendar days in Israel. The writer and director can ignore all references and prioritize the owner's brief and original material.
