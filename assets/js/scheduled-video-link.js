for (const linkBlock of document.querySelectorAll("[data-video-publish-at]")) {
  const publishAt = Date.parse(linkBlock.dataset.videoPublishAt);
  if (!Number.isFinite(publishAt)) continue;

  function showWhenPublished() {
    const remaining = publishAt - Date.now();
    if (remaining <= 0) {
      linkBlock.hidden = false;
    } else {
      setTimeout(showWhenPublished, Math.min(remaining, 2147483647));
    }
  }

  showWhenPublished();
}
