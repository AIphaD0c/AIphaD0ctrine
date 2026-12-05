"""Fixed Blender renderer for a normalized, owner-approved still."""
import os
import sys

import bpy

width, height = (int(value) for value in sys.argv[sys.argv.index("--") + 1:])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.mesh.primitive_plane_add(size=2)
plane = bpy.context.object
plane.scale.y = height / width
material = bpy.data.materials.new("Approved still")
material.use_nodes = True
nodes = material.node_tree.nodes
nodes.clear()
image = nodes.new("ShaderNodeTexImage")
image.image = bpy.data.images.load(os.path.abspath("normalized.png"), check_existing=False)
image.interpolation = "Closest"
emit = nodes.new("ShaderNodeEmission")
out = nodes.new("ShaderNodeOutputMaterial")
material.node_tree.links.new(image.outputs["Color"], emit.inputs["Color"])
material.node_tree.links.new(emit.outputs[0], out.inputs["Surface"])
plane.data.materials.append(material)
bpy.ops.object.camera_add(location=(0, 0, 2))
camera = bpy.context.object
camera.data.type = "ORTHO"
camera.data.ortho_scale = 2
scene.camera = camera
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 2
scene.render.threads_mode = "FIXED"
scene.render.threads = 2
scene.view_settings.view_transform = "Standard"
scene.render.resolution_x = width
scene.render.resolution_y = height
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.render.filepath = os.path.abspath("frame.png")
bpy.ops.render.render(write_still=True)
