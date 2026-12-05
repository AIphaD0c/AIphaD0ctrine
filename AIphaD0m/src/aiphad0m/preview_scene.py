"""Reviewed, synthetic Blender scene; no imported assets or executable input.

Run only by the E4 test adapter using a pinned Blender executable. All scene
content is defined here. The three arguments are bounded integers, not paths.
"""
import math
import os
import sys

import bpy
from mathutils import Vector


def parameters():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 3 or any(not x.isascii() or not x.isdecimal() for x in args):
        raise ValueError("invalid_preview_parameters")
    width, height, frames = map(int, args)
    if (width, height) not in {(320, 180), (640, 360), (1280, 720)} or not 1 <= frames <= 120:
        raise ValueError("preview_limit")
    return width, height, frames


def aim(obj, point):
    obj.rotation_euler = (Vector(point) - obj.location).to_track_quat("-Z", "Y").to_euler()


def material(name, color, metallic=0.0, roughness=0.45):
    value = bpy.data.materials.new(name)
    value.use_nodes = True
    shader = value.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    return value


def area(name, location, energy, size, color):
    data = bpy.data.lights.new(name, "AREA")
    data.energy, data.shape, data.size, data.color = energy, "DISK", size, color
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    aim(obj, (0, 0, 0.9))


def main():
    width, height, frames = parameters()
    # No .blend file is opened, and no external content is loaded.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.mesh.primitive_cube_add(size=1.5, location=(0, 0, 1.15))
    cube = bpy.context.object
    cube.name = "Synthetic signal"
    cube.data.materials.append(material("Silicon", (0.08, 0.38, 0.58), 0.55))
    bevel = cube.modifiers.new("Fixed bevel", "BEVEL")
    bevel.width, bevel.segments = 0.08, 3

    bpy.ops.mesh.primitive_plane_add(size=20)
    bpy.context.object.data.materials.append(material("Carbon", (0.055, 0.055, 0.055)))
    bpy.ops.object.camera_add(location=(4.5, -6.5, 3.5))
    camera = bpy.context.object
    aim(camera, (0, 0, 1))
    camera.data.lens = 48
    scene.camera = camera
    area("Key", (2, -3, 5), 650, 4, (1.0, 0.88, 0.72))
    area("Rim", (-3, 2, 4), 450, 3, (0.55, 0.75, 1.0))
    scene.world = bpy.data.worlds.new("Synthetic world")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.08, 0.08, 0.08, 1)

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 8
    scene.cycles.seed = 0
    scene.cycles.use_adaptive_sampling = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 2
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.fps = 24
    scene.render.fps_base = 1.0
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.film_transparent = False
    scene.render.use_file_extension = True
    scene.frame_start, scene.frame_end = 1, frames

    # Adapter supplies a fresh private cwd. No argument can change this path.
    for frame in range(1, frames + 1):
        scene.frame_set(frame)
        cube.rotation_euler = (0.10, 0.12, 2 * math.pi * (frame - 1) / max(1, frames))
        scene.render.filepath = os.path.join(os.getcwd(), "frames", f"frame-{frame:04d}.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
