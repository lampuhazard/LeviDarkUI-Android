// SPDX-License-Identifier: GPL-3.0-only

#pragma once

#include <pl/Mod.hpp>

namespace levidarkui {

/// Native mod entry point invoked by the Preloader lifecycle.
class Mod final {
public:
  bool load(pl::mod::ModContext &context);
  bool enable(pl::mod::ModContext &context);
  bool disable(pl::mod::ModContext &context);
  bool unload(pl::mod::ModContext &context);
};

} // namespace levidarkui
