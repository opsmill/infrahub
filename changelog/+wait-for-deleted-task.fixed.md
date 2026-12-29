Fixed a task that never ended, a regression introduced in 1.11.11, when it waited for the result of another task that was deleted before the result was read: the waiting task now fails with an error.
