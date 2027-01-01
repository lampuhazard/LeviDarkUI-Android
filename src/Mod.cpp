// SPDX-License-Identifier: GPL-3.0-only

#include "levidarkui/Mod.hpp"

#include <pl/Logger.hpp>

PL_REGISTER_MOD(levidarkui::Mod, levidarkui::Mod{})

namespace levidarkui {
namespace {

/// Logs the metadata and paths resolved by the Preloader for this mod.
void logModContext(pl::mod::ModContext &context) {
  const auto &info = context.info();
  context.logger().info(
      "context: id='{}' name='{}' author='{}' version='{}' entry='{}' "
      "modRoot='{}' dataDir='{}' configDir='{}' resourceDir='{}'",
      info.id, info.displayName, info.author, info.version,
      info.entryPath.string(), context.modRootPath().string(),
      context.dataDir().string(), context.configDir().string(),
      context.resourceDir().string());
}

} // namespace

bool Mod::load(pl::mod::ModContext &context) {
  context.logger().info("load: LeviDarkUI native mod");
  logModContext(context);
  return true;
}

bool Mod::enable(pl::mod::ModContext &context) {
  context.logger().info(
      "enable: bundled Dark UI pack is installed and activated by LeviLauncher "
      "before Minecraft starts (requires LeviLauncher 1.5.19+)");
  return true;
}

bool Mod::disable(pl::mod::ModContext &context) {
  context.logger().info("disable");
  return true;
}

bool Mod::unload(pl::mod::ModContext &context) {
  // Bundled resource packs are owned by LeviLauncher: it removes packs from
  // mods/<mod>/resources/minecraft_resource_packs/ on the next launch after the
  // mod is disabled or removed. The mod itself writes nothing outside its
  // folder.
  context.logger().info("unload");
  return true;
}

} // namespace levidarkui
