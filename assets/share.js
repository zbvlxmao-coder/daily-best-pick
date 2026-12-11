/* 데일리 베스트 픽 — '링크 복사(공유)' 버튼 (의존성 없음) */
(function () {
  "use strict";

  var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-share]"));
  if (!buttons.length) return;

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.top = "-1000px";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (error) {
        ok = false;
      }
      document.body.removeChild(area);
      ok ? resolve() : reject(new Error("copy failed"));
    });
  }

  function flash(button, text) {
    var label = button.querySelector("[data-share-label]");
    if (!label) return;
    var original = label.getAttribute("data-original") || label.textContent;
    label.setAttribute("data-original", original);
    label.textContent = text;
    button.classList.add("is-copied");
    window.clearTimeout(button._shareTimer);
    button._shareTimer = window.setTimeout(function () {
      label.textContent = original;
      button.classList.remove("is-copied");
    }, 2200);
  }

  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      var url = button.getAttribute("data-share-url") || window.location.href;
      url = url.split("#")[0];
      copyText(url).then(
        function () {
          flash(button, "복사됐어요!");
        },
        function () {
          flash(button, "주소창 링크를 복사해 주세요");
        }
      );
    });
  });
})();
