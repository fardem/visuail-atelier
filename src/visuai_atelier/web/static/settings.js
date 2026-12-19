// Settings: a button with data-default-for writes its data-default into the field with that id; the rows of
// .folder-order move with ↑ and ↓ or by dragging, and the form sends the ticked folders in row order.
(function () {
  "use strict";

  var HOLD_MS = 250; // as in generate.js: a finger holds a row this long before it moves
  var MOUSE_START = 5; // pixels the mouse moves with the button down before a drag starts
  var TOUCH_SLOP = 10; // a finger moving this far before the hold ends scrolls the page instead

  document.addEventListener("click", function (event) {
    var button = event.target.closest("button[data-default-for]");
    var field = button ? document.getElementById(button.getAttribute("data-default-for")) : null;
    if (field) {
      field.value = button.getAttribute("data-default");
      field.focus();
    }
  });

  /* ---- Folder order ---- */

  // ↑ on the first row and ↓ on the last are disabled; a focused arrow that gets disabled hands the focus on.
  function showEnds(list) {
    var rows = list.children;
    Array.prototype.forEach.call(rows, function (row, index) {
      var up = row.querySelector('[data-move="-1"]');
      var down = row.querySelector('[data-move="1"]');
      var focused = document.activeElement;
      up.disabled = index === 0;
      down.disabled = index === rows.length - 1;
      if (focused === up && up.disabled) {
        down.focus();
      } else if (focused === down && down.disabled) {
        up.focus();
      }
    });
  }

  // The neighbour moves, not the row, so the focused arrow keeps the focus.
  document.addEventListener("click", function (event) {
    var button = event.target.closest(".folder-order [data-move]");
    if (!button) {
      return;
    }
    var row = button.closest("li");
    var list = row.parentNode;
    if (button.getAttribute("data-move") === "-1" && row.previousElementSibling) {
      list.insertBefore(row.previousElementSibling, row.nextElementSibling);
    } else if (button.getAttribute("data-move") === "1" && row.nextElementSibling) {
      list.insertBefore(row.nextElementSibling, row);
    }
    showEnds(list);
  });

  var drag = null;
  var dropped = false; // the click that follows the end of a drag does not tick the checkbox

  function startDrag() {
    drag.active = true;
    drag.row.classList.add("dragging");
    document.body.classList.add("row-dragging");
    try {
      drag.row.setPointerCapture(drag.pointerId);
    } catch (error) {
      // the pointer is already gone; the next pointer event ends the drag
    }
  }

  // The row goes before the first other row whose middle lies below the pointer.
  function follow() {
    var list = drag.row.parentNode;
    var before = null;
    Array.prototype.some.call(list.children, function (row) {
      if (row === drag.row) {
        return false;
      }
      var box = row.getBoundingClientRect();
      before = drag.y < box.top + box.height / 2 ? row : null;
      return before !== null;
    });
    if (before !== drag.row.nextElementSibling) {
      list.insertBefore(drag.row, before);
      showEnds(list);
    }
  }

  function endDrag() {
    clearTimeout(drag.timer);
    if (drag.active) {
      drag.row.classList.remove("dragging");
      document.body.classList.remove("row-dragging");
      dropped = true;
      setTimeout(function () {
        dropped = false;
      }, 0);
    }
    drag = null;
  }

  document.addEventListener("pointerdown", function (event) {
    var row = event.target.closest(".folder-order li");
    if (drag || !row || event.button !== 0 || event.target.closest("input, button")) {
      return;
    }
    drag = { row: row, pointerId: event.pointerId, touch: event.pointerType !== "mouse", startY: event.clientY,
      y: event.clientY, active: false, timer: null };
    if (drag.touch) {
      drag.timer = setTimeout(function () {
        if (drag && !drag.active) {
          startDrag();
        }
      }, HOLD_MS);
    }
  });

  document.addEventListener("pointermove", function (event) {
    if (!drag || event.pointerId !== drag.pointerId) {
      return;
    }
    drag.y = event.clientY;
    if (!drag.active) {
      var moved = Math.abs(drag.y - drag.startY);
      if (drag.touch && moved > TOUCH_SLOP) {
        endDrag(); // a swipe: let the page scroll
      } else if (!drag.touch && moved >= MOUSE_START) {
        startDrag();
      }
      return;
    }
    event.preventDefault();
    follow();
  });

  ["pointerup", "pointercancel"].forEach(function (type) {
    document.addEventListener(type, function (event) {
      if (drag && event.pointerId === drag.pointerId) {
        endDrag();
      }
    });
  });

  document.addEventListener("click", function (event) {
    if (dropped) {
      dropped = false;
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);

  // While a finger drags, the page must not scroll and no context menu may open.
  document.addEventListener("touchmove", function (event) {
    if (drag && drag.active) {
      event.preventDefault();
    }
  }, { passive: false });

  document.addEventListener("contextmenu", function (event) {
    if (drag && event.target.closest && event.target.closest(".folder-order li")) {
      event.preventDefault();
    }
  });
})();
