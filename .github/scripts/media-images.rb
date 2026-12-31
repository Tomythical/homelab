#!/usr/bin/env ruby
# Extract references without interpreting YAML tags or executing manifest content.
require 'psych'
require 'set'

images = Set.new
visit = lambda do |node|
  if node.is_a?(Psych::Nodes::Mapping)
    node.children.each_slice(2) do |key, value|
      next unless key.is_a?(Psych::Nodes::Scalar) && key.value == 'image'

      if value.is_a?(Psych::Nodes::Scalar)
        images.add(value.value)
      elsif value.is_a?(Psych::Nodes::Mapping)
        fields = value.children.each_slice(2).to_h do |k, v|
          [k.respond_to?(:value) ? k.value : nil, v.respond_to?(:value) ? v.value : nil]
        end
        images.add("#{fields['repository']}:#{fields['tag']}") if fields['repository'] && fields['tag']
      end
    end
  end
  node.children&.each { |child| visit.call(child) } if node.respond_to?(:children)
end

Dir.glob('apps/media-server/**/*.{yaml,yml}').sort.each do |path|
  next if File.symlink?(path)
  visit.call(Psych.parse_stream(File.read(path), filename: path))
end
abort 'No media images discovered' if images.empty?
images.sort.each do |image|
  abort "Invalid image reference: #{image.inspect}" unless image.match?(/\A[a-zA-Z0-9][a-zA-Z0-9._\/:@-]*\z/)
  puts image
end
