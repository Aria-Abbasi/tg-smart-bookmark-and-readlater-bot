(function () {
  "use strict";

  var article = document.getElementById("article");
  var progress = document.getElementById("reading-progress");

  function authHeaders() {
    var headers = { "Content-Type": "application/json" };
    if (!article) {
      return headers;
    }
    if (article.dataset.authMode === "dashboard") {
      headers["X-Dashboard-Token"] = article.dataset.authToken || "";
    } else {
      headers["X-Reader-Token"] = article.dataset.authToken || "";
    }
    return headers;
  }

  async function parseJson(response) {
    try {
      return await response.json();
    } catch (error) {
      return {};
    }
  }

  function updateProgress() {
    if (!article || !progress) {
      return;
    }
    var rect = article.getBoundingClientRect();
    var height = article.offsetHeight;
    var viewport = window.innerHeight || document.documentElement.clientHeight;
    var total = height - viewport;
    var value = total > 0 ? (-rect.top / total) * 100 : 100;
    progress.value = Math.min(100, Math.max(0, value));
  }

  window.addEventListener("scroll", updateProgress, { passive: true });
  window.addEventListener("resize", updateProgress);
  updateProgress();

  var findInput = document.getElementById("find-input");
  var findButton = document.getElementById("find-button");
  var findStatus = document.getElementById("find-status");

  function setFindStatus(message) {
    if (findStatus) {
      findStatus.textContent = message;
    }
  }

  function locateText(query) {
    if (!article) {
      return null;
    }
    var walker = document.createTreeWalker(article, NodeFilter.SHOW_TEXT);
    var chunks = [];
    var fullText = "";
    var node = walker.nextNode();
    while (node) {
      chunks.push({ node: node, start: fullText.length });
      fullText += node.nodeValue;
      node = walker.nextNode();
    }
    var index = fullText.toLowerCase().indexOf(query.toLowerCase());
    if (index < 0) {
      return null;
    }
    var endIndex = index + query.length;
    var startPoint = null;
    var endPoint = null;
    chunks.forEach(function (chunk) {
      var length = chunk.node.nodeValue.length;
      if (!startPoint && index >= chunk.start && index <= chunk.start + length) {
        startPoint = { node: chunk.node, offset: index - chunk.start };
      }
      if (!endPoint && endIndex >= chunk.start && endIndex <= chunk.start + length) {
        endPoint = { node: chunk.node, offset: endIndex - chunk.start };
      }
    });
    if (!startPoint || !endPoint) {
      return null;
    }
    var range = document.createRange();
    range.setStart(startPoint.node, startPoint.offset);
    range.setEnd(endPoint.node, endPoint.offset);
    return range;
  }

  function findInArticle() {
    if (!findInput) {
      return;
    }
    var query = (findInput.value || "").trim();
    if (!query) {
      setFindStatus("Enter text to find in this article.");
      return;
    }
    var range = locateText(query);
    if (!range) {
      setFindStatus("No match in this article.");
      return;
    }
    var selection = window.getSelection();
    if (selection) {
      selection.removeAllRanges();
      selection.addRange(range);
    }
    var rect = range.getBoundingClientRect();
    window.scrollTo({
      top: window.scrollY + rect.top - 120,
      behavior: "smooth",
    });
    setFindStatus("Match found.");
  }

  if (findButton) {
    findButton.addEventListener("click", findInArticle);
  }
  if (findInput) {
    findInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        findInArticle();
      }
    });
  }

  var printButton = document.getElementById("print-button");
  if (printButton) {
    printButton.addEventListener("click", function () {
      window.print();
    });
  }

  var backButton = document.getElementById("back-button");
  if (backButton) {
    backButton.addEventListener("click", function () {
      if (window.history.length > 1) {
        window.history.back();
      } else {
        window.location.href = "/";
      }
    });
  }

  var tagChips = document.getElementById("tag-chips");
  var tagInput = document.getElementById("tag-input");
  var tagAdd = document.getElementById("tag-add");
  var tagStatus = document.getElementById("tag-status");

  function setTagStatus(message) {
    if (tagStatus) {
      tagStatus.textContent = message;
    }
  }

  function bindTagRemove(button) {
    button.addEventListener("click", function () {
      updateTags({ remove: [button.getAttribute("data-tag") || ""] });
    });
  }

  function renderTags(tags) {
    if (!tagChips) {
      return;
    }
    while (tagChips.firstChild) {
      tagChips.removeChild(tagChips.firstChild);
    }
    (tags || []).forEach(function (tag) {
      var item = document.createElement("li");
      var label = document.createElement("span");
      label.textContent = "#" + tag;
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "tag-remove";
      remove.setAttribute("data-tag", tag);
      remove.setAttribute("aria-label", "Remove tag " + tag);
      remove.textContent = "Remove";
      remove.addEventListener("click", function () {
        updateTags({ remove: [tag] });
      });
      item.appendChild(label);
      item.appendChild(remove);
      tagChips.appendChild(item);
    });
  }

  async function updateTags(payload) {
    if (!article) {
      return;
    }
    setTagStatus("Saving tags");
    try {
      var response = await fetch(
        "/api/bookmarks/" + encodeURIComponent(article.dataset.bookmarkId) + "/tags",
        {
          method: "POST",
          headers: authHeaders(),
          body: JSON.stringify(payload),
        }
      );
      var data = await parseJson(response);
      if (!response.ok) {
        throw new Error(data.detail || "Tags could not be saved.");
      }
      renderTags(data.tags);
      setTagStatus("Tags updated.");
    } catch (error) {
      setTagStatus(error.message || "Tags could not be saved.");
    }
  }

  if (tagChips) {
    Array.prototype.forEach.call(
      tagChips.querySelectorAll(".tag-remove"),
      bindTagRemove
    );
  }

  if (tagAdd && tagInput) {
    tagAdd.addEventListener("click", function () {
      var value = (tagInput.value || "").trim();
      if (!value) {
        setTagStatus("Enter a tag name first.");
        return;
      }
      updateTags({ add: [value] });
      tagInput.value = "";
    });
    tagInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        tagAdd.click();
      }
    });
  }

  var button = document.getElementById("highlight-button");
  var status = document.getElementById("highlight-status");
  var list = document.getElementById("highlight-list");

  function setStatus(message) {
    if (status) {
      status.textContent = message;
    }
  }

  function addHighlight(highlight) {
    if (!list) {
      return;
    }
    var empty = document.getElementById("no-highlights");
    if (empty) {
      empty.remove();
    }
    var item = document.createElement("li");
    item.className = "highlight";
    var quote = document.createElement("blockquote");
    quote.textContent = highlight.quote;
    item.appendChild(quote);

    var date = document.createElement("p");
    date.className = "highlight-date";
    date.textContent = "Saved " + (highlight.created_at || "").slice(0, 10);
    item.appendChild(date);
    list.appendChild(item);
  }

  if (button && article) {
    button.addEventListener("click", async function () {
      var selection = window.getSelection();
      if (!selection || selection.rangeCount === 0 || selection.isCollapsed) {
        setStatus("Select a passage in the article first.");
        return;
      }
      var range = selection.getRangeAt(0);
      if (!article.contains(range.commonAncestorContainer)) {
        setStatus("Only text inside the article can be highlighted.");
        return;
      }
      var selectedText = selection.toString();
      var quote = selectedText.trim();
      if (!quote) {
        setStatus("Select a passage in the article first.");
        return;
      }
      var prefix = document.createRange();
      prefix.selectNodeContents(article);
      prefix.setEnd(range.startContainer, range.startOffset);
      var start = prefix.toString().length;
      var end = start + selectedText.length;

      button.disabled = true;
      setStatus("Saving highlight");
      try {
        var response = await fetch(
          "/api/bookmarks/" + encodeURIComponent(article.dataset.bookmarkId) + "/highlight",
          {
            method: "POST",
            headers: authHeaders(),
            body: JSON.stringify({ quote: quote, start_offset: start, end_offset: end }),
          }
        );
        var payload = await parseJson(response);
        if (!response.ok) {
          throw new Error(payload.detail || "The highlight could not be saved.");
        }
        addHighlight(payload);
        selection.removeAllRanges();
        setStatus("Highlight saved.");
      } catch (error) {
        setStatus(error.message || "The highlight could not be saved.");
      } finally {
        button.disabled = false;
      }
    });
  }
})();
