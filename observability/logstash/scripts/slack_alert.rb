# CodeGuardian AI - Logstash ruby filter: ERROR / CRITICAL log line -> Slack message (Block Kit JSON).
#
# Called only for ERROR and CRITICAL events (see pipeline/logstash.conf). It:
#   1. throttles: at most one Slack message per (service, logger) every `throttle_seconds`;
#      the next message says how many similar errors were held back in between,
#   2. builds the Slack payload and stores it in [@metadata][slack_payload]
#      (@metadata is never written to Elasticsearch); the http output posts it to Slack.
# If SLACK_WEBHOOK_URL_LOGS is not set (placeholder), nothing is sent.
require 'json'
require 'erb'

def register(params)
  @throttle   = (params['throttle_seconds'] || '300').to_i
  @kibana     = (params['kibana_url'] || 'http://localhost:15601').chomp('/')
  @jaeger     = (params['jaeger_url'] || 'http://localhost:16686').chomp('/')
  url         = ENV['SLACK_WEBHOOK_URL_LOGS'].to_s.strip
  @enabled    = url.start_with?('http') && !url.include?('NOT_CONFIGURED')
  @mutex      = Mutex.new
  @last_sent  = {}
  @held_back  = Hash.new(0)
  puts "[slack_alert] Slack log alerts #{@enabled ? 'ENABLED' : 'DISABLED (set SLACK_WEBHOOK_URL in .env)'}, " \
       "throttle #{@throttle}s per service/logger"
end

def filter(event)
  return [event] unless @enabled

  service = (event.get('service') || 'unknown').to_s
  key     = "#{service}|#{event.get('logger')}"
  now     = Time.now.to_f
  held    = nil
  @mutex.synchronize do
    last = @last_sent[key]
    if last.nil? || now - last >= @throttle
      @last_sent[key] = now
      held = @held_back.delete(key) || 0
    else
      @held_back[key] += 1
    end
    @last_sent.delete_if { |_, t| now - t > @throttle * 4 } if @last_sent.size > 500
  end
  return [event] if held.nil?                       # throttled: stored in Elasticsearch, not sent

  event.set('[@metadata][slack_payload]', JSON.generate(slack_payload(event, service, held)))
  [event]
rescue StandardError => e
  puts "[slack_alert] could not build Slack message: #{e.class}: #{e.message}"
  [event]
end

# ---------------------------------------------------------------- helpers
def esc(text)                                       # Slack mrkdwn needs &, <, > escaped
  text.to_s.gsub('&', '&amp;').gsub('<', '&lt;').gsub('>', '&gt;')
end

def code_block(text, max)
  t = text.to_s.gsub('```', "'''")
  t = "...#{t[-max..]}" if t.length > max         # keep the end: the last lines of a traceback matter most
  "```#{esc(t)}```"
end

def kibana_link(scan_id, service)
  query = scan_id ? %(scan_id:"#{scan_id}") : %(service:"#{service}" and level:("ERROR" or "CRITICAL"))
  "#{@kibana}/app/discover#/?_g=(time:(from:now-1h,to:now))" \
    "&_a=(dataSource:(dataViewId:codeguardian-logs,type:dataView)," \
    "query:(language:kuery,query:'#{ERB::Util.url_encode(query)}'))"
end

def slack_payload(event, service, held)
  level    = (event.get('level') || 'ERROR').to_s
  message  = event.get('message').to_s
  scan_id  = event.get('scan_id')
  step     = event.get('step')
  trace_id = event.get('trace_id')
  icon     = level == 'CRITICAL' ? ':red_circle:' : ':large_orange_circle:'

  fields = [
    { type: 'mrkdwn', text: "*Service:*\n`#{esc(service)}`" },
    { type: 'mrkdwn', text: "*Level:*\n`#{esc(level)}`" },
    { type: 'mrkdwn', text: "*Logger:*\n`#{esc(event.get('logger') || '-')}`" },
    { type: 'mrkdwn', text: "*Time:*\n#{esc(event.get('@timestamp'))}" }
  ]
  fields << { type: 'mrkdwn', text: "*Scan:*\n`#{esc(scan_id)}`" } if scan_id
  fields << { type: 'mrkdwn', text: "*Step:*\n`#{esc(step)}`" } if step

  blocks = [
    { type: 'header', text: { type: 'plain_text', emoji: true,
                              text: "#{level} log - #{service}"[0, 150] } },
    { type: 'section', text: { type: 'mrkdwn', text: code_block(message, 1500) } },
    { type: 'section', fields: fields }
  ]
  if (exc = event.get('exception'))
    blocks << { type: 'section', text: { type: 'mrkdwn', text: "*Exception (last lines):*\n#{code_block(exc, 1200)}" } }
  end
  if held.positive?
    blocks << { type: 'context', elements: [{ type: 'mrkdwn',
      text: ":mute: #{held} similar error(s) from this service/logger were held back in the last #{@throttle / 60} min (all are in Kibana)." }] }
  end

  buttons = [{ type: 'button', text: { type: 'plain_text', text: 'Open in Kibana' }, url: kibana_link(scan_id, service) }]
  if trace_id
    buttons << { type: 'button', text: { type: 'plain_text', text: 'Open trace in Jaeger' }, url: "#{@jaeger}/trace/#{trace_id}" }
  end
  blocks << { type: 'actions', elements: buttons }
  blocks << { type: 'context', elements: [{ type: 'mrkdwn', text: 'CodeGuardian AI | Logstash (ELK) log alert' }] }

  { text: "#{icon} #{level} in #{service}: #{esc(message[0, 200])}",   # notification / fallback text
    blocks: blocks }
end
