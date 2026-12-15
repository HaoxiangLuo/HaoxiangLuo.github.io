(function () {
  "use strict";

  document.querySelectorAll("[data-project-video]").forEach(function (stage) {
    var video = stage.querySelector("video");
    var play = stage.querySelector("[data-project-play]");

    if (!play || !video) return;
    // Keep native controls as a fallback, and restore them on playback.
    video.controls = false;
    play.hidden = false;
    play.addEventListener("click", function () {
      video.controls = true;
      video.play().catch(function () { play.hidden = true; video.focus(); });
    });
    video.addEventListener("playing", function () {
      if (document.activeElement === play) video.focus();
      play.hidden = true;
    });
    video.addEventListener("ended", function () { video.controls = false; play.hidden = false; });
  });
}());
