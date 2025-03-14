"""Finite-state machine states for interactive text inputs."""

from aiogram.fsm.state import State, StatesGroup


class SearchStates(StatesGroup):
    waiting_query = State()


class TagStates(StatesGroup):
    waiting_new_tag = State()


class FilterStates(StatesGroup):
    waiting_tag = State()
