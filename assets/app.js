/* 데일리 베스트 픽 — 카테고리 탭 · 검색 · 필터 · 정렬 (의존성 없음) */
(function () {
  "use strict";

  var PER_SECTION = 24;
  var sections = Array.prototype.slice.call(document.querySelectorAll("section.cat"));
  var tabs = Array.prototype.slice.call(document.querySelectorAll(".tab"));
  var searchInput = document.getElementById("q");
  var sortSelect = document.getElementById("sort");
  var rocketOnly = document.getElementById("rocketOnly");
  var resultCount = document.getElementById("resultCount");
  var emptyNote = document.getElementById("empty");

  var state = {
    cat: "all",
    query: "",
    sort: "rank",
    rocket: false
  };
  var expanded = {};

  function cardsOf(section) {
    return Array.prototype.slice.call(section.querySelectorAll(".card"));
  }

  function setTab(cat, pushHash) {
    state.cat = cat;
    tabs.forEach(function (tab) {
      var active = tab.getAttribute("data-cat") === cat;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (pushHash && window.history && history.replaceState) {
      var url = cat === "all"
        ? window.location.pathname + window.location.search
        : "#" + cat;
      history.replaceState(null, "", url);
    }
  }

  function sortCards(section) {
    var grid = section.querySelector(".grid");
    if (!grid) return;
    var cards = cardsOf(section);
    cards.sort(function (a, b) {
      if (state.sort === "price-asc") {
        return Number(a.getAttribute("data-price")) - Number(b.getAttribute("data-price"));
      }
      if (state.sort === "price-desc") {
        return Number(b.getAttribute("data-price")) - Number(a.getAttribute("data-price"));
      }
      return Number(a.getAttribute("data-rank")) - Number(b.getAttribute("data-rank"));
    });
    cards.forEach(function (card) { grid.appendChild(card); });
  }

  function apply() {
    var query = state.query.trim().toLowerCase();
    var searching = query.length > 0;
    var visibleTotal = 0;

    sections.forEach(function (section) {
      var cat = section.getAttribute("data-cat");
      var categoryMatches = searching || state.cat === "all" || state.cat === cat;
      var limit = (searching || expanded[cat]) ? Infinity : PER_SECTION;
      var shown = 0;

      cardsOf(section).forEach(function (card) {
        var nameMatches = !searching || card.getAttribute("data-name").indexOf(query) !== -1;
        var rocketMatches = !state.rocket || card.getAttribute("data-rocket") === "1";
        var visible = categoryMatches && nameMatches && rocketMatches && shown < limit;
        card.hidden = !visible;
        if (visible) shown += 1;
      });

      section.hidden = shown === 0;
      visibleTotal += shown;

      var more = section.querySelector(".more");
      if (more) {
        var total = cardsOf(section).filter(function (card) {
          var nameMatches = !searching || card.getAttribute("data-name").indexOf(query) !== -1;
          var rocketMatches = !state.rocket || card.getAttribute("data-rocket") === "1";
          return nameMatches && rocketMatches;
        }).length;
        more.hidden = searching || shown >= total;
        if (!more.hidden) {
          more.textContent = "더 보기 (" + (total - shown) + "개)";
        }
      }
    });

    if (emptyNote) emptyNote.hidden = visibleTotal !== 0;
    if (resultCount) {
      var filtering = searching || state.rocket || state.cat !== "all";
      resultCount.hidden = !filtering;
      if (filtering) resultCount.textContent = visibleTotal + "개 상품";
    }
  }

  tabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      setTab(tab.getAttribute("data-cat"), true);
      apply();
    });
  });

  if (searchInput) {
    searchInput.addEventListener("input", function () {
      state.query = searchInput.value;
      apply();
    });
  }

  if (sortSelect) {
    sortSelect.addEventListener("change", function () {
      state.sort = sortSelect.value;
      sections.forEach(sortCards);
      apply();
    });
  }

  if (rocketOnly) {
    rocketOnly.addEventListener("change", function () {
      state.rocket = rocketOnly.checked;
      apply();
    });
  }

  Array.prototype.slice.call(document.querySelectorAll(".more")).forEach(function (button) {
    button.addEventListener("click", function () {
      expanded[button.getAttribute("data-more")] = true;
      apply();
    });
  });

  var hash = (window.location.hash || "").replace("#", "");
  if (hash && document.getElementById("cat-" + hash)) setTab(hash, false);
  sections.forEach(sortCards);
  apply();
})();
